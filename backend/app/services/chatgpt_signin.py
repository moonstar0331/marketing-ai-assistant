import asyncio
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4

import httpx
import jwt

from app.db.documents import Conflict

ISSUER = "https://auth.openai.com"
OAUTH_ROOT = ISSUER + "/api/accounts"
RESOURCE = "https://api.openai.com/v1"
CALLBACK_PATH = "/auth/chatgpt/callback"
LOGIN_SECONDS = 600
PLAN_SCOPES = {"resource.invoke", "chatgpt.tokens.use.direct"}
CLIENT_ID = re.compile(r"[A-Za-z0-9_.~-]{2,210}")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")


class ChatGPTConnectionError(Conflict):
    pass


@dataclass(frozen=True)
class SignInAttempt:
    session: str
    cookie: str
    state: str
    nonce: str
    verifier: str
    client_id: str | None
    expires_at: float


class ChatGPTSignIn:
    def __init__(self, origin: str, data_dir: Path, transport=None):
        self.callback = origin + CALLBACK_PATH
        self.path = data_dir / ".chatgpt" / "credentials.json"
        self.transport = transport
        self.lock = asyncio.Lock()
        self.pending: SignInAttempt | None = None
        self.state = self._load()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"host": f"urn:uuid:{uuid4()}", "active": None, "accounts": {}}
        except (OSError, ValueError):
            return {"host": f"urn:uuid:{uuid4()}", "active": None, "accounts": {}}

    def _save(self, state: dict) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as output:
            temporary = Path(output.name)
            try:
                json.dump(state, output, ensure_ascii=False)
                output.close()
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)
        self.state = state

    def active(self) -> dict | None:
        state = self.state
        return state["accounts"].get(state["active"])

    def public_status(self) -> dict:
        state = self.state
        return {"active": state["active"], "accounts": [
            {"id": client_id, "label": profile["label"]} for client_id, profile in state["accounts"].items()
        ]}

    async def start(self, session: str, client_id: str | None) -> tuple[str, str]:
        async with self.lock:
            if client_id and client_id not in self.state["accounts"]:
                raise KeyError(client_id)
            if not self.path.is_file():
                self._save(self.state)
            attempt = SignInAttempt(session, secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32),
                                    secrets.token_urlsafe(64), client_id, time.monotonic() + LOGIN_SECONDS)
            self.pending = attempt
            challenge = urlsafe_b64encode(hashlib.sha256(attempt.verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
            params = {
                "client_id": client_id or "dynamic_agent_client", "ext_agent_host_id": self.state["host"],
                "response_type": "code", "redirect_uri": self.callback, "resource": RESOURCE,
                "scope": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct",
                "state": attempt.state, "nonce": attempt.nonce, "code_challenge": challenge, "code_challenge_method": "S256",
            }
            if not client_id:
                params["agent_name_hint"] = "Marketing AI Assistant"
            return f"{OAUTH_ROOT}/authorize?{urlencode(params)}", attempt.cookie

    async def _request(self, method, url, **kwargs):
        async with httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False, transport=self.transport) as client:
            response = await client.request(method, url, **kwargs)
            response.raise_for_status()
            return response

    async def _exchange(self, **form) -> dict:
        response = await self._request("POST", OAUTH_ROOT + "/oauth/token", data={**form, "resource": RESOURCE})
        return response.json()

    @staticmethod
    def _credentials(token: dict, previous: dict | None = None) -> dict:
        previous = previous or {}
        scope = token.get("scope")
        scopes = scope.split() if isinstance(scope, str) else previous.get("scopes", [])
        if not PLAN_SCOPES.issubset(scopes):
            raise ChatGPTConnectionError("이 계정에서 ChatGPT 플랜으로 모델을 사용할 권한을 받지 못했습니다.")
        access = token["access_token"]
        refresh = token.get("refresh_token", previous.get("refresh_token"))
        expires = token["expires_in"]
        if (not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh
                or type(expires) is not int or expires <= 0 or token.get("token_type", "Bearer").casefold() != "bearer"):
            raise ValueError("Invalid credential fields")
        return {"access_token": access, "refresh_token": refresh, "scopes": scopes, "expires_at": time.time() + expires}

    async def _identity(self, token: str, client_id: str, nonce: str) -> dict:
        if not isinstance(token, str) or len(token) > 65536:
            raise ValueError("Invalid ID token")
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise ValueError("Invalid ID token header")
        response = await self._request("GET", ISSUER + "/.well-known/jwks.json")
        keys = [key for key in response.json()["keys"] if key.get("kid") == header["kid"]]
        if len(keys) != 1 or keys[0].get("kty") != "RSA" or keys[0].get("use", "sig") != "sig":
            raise ValueError("Unknown signing key")
        key = jwt.PyJWK.from_dict(keys[0], algorithm="RS256").key
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=client_id, issuer=ISSUER, leeway=5,
                            options={"require": ["iss", "aud", "sub", "exp", "iat", "nonce"]})
        if claims["nonce"] != nonce or not claims["sub"].strip():
            raise ValueError("Invalid ID token identity")
        audience = claims["aud"]
        if (isinstance(audience, list) and len(audience) > 1 or "azp" in claims) and claims.get("azp") != client_id:
            raise ValueError("Invalid authorized party")
        return claims

    async def finish(self, query, cookie: str, session_valid, disable_external) -> str:
        async with self.lock:
            attempt = self.pending
            if (not attempt or attempt.expires_at < time.monotonic() or not session_valid(attempt.session)
                    or not secrets.compare_digest(cookie.encode(), attempt.cookie.encode())
                    or not secrets.compare_digest(query.get("state", "").encode(), attempt.state.encode())):
                return "expired"
            self.pending = None
            if query.get("error"):
                return "declined" if query["error"] == "access_denied" else "unavailable"
            client_id = query.get("client_id") or attempt.client_id
            code = query.get("code")
            if (not code or len(code) > 8192 or not client_id or client_id == "dynamic_agent_client" or not CLIENT_ID.fullmatch(client_id)
                    or (attempt.client_id and client_id != attempt.client_id) or query.get("iss", ISSUER) != ISSUER):
                return "failed"
            try:
                token = await self._exchange(grant_type="authorization_code", client_id=client_id, code=code,
                                             code_verifier=attempt.verifier, redirect_uri=self.callback)
                identity = await self._identity(token["id_token"], client_id, attempt.nonce)
                credentials = self._credentials(token)
                previous = self.state["accounts"].get(client_id)
                if previous and previous["subject"] != identity["sub"]:
                    return "failed"
                if not session_valid(attempt.session):
                    return "expired"
                first = not any(saved["subject"] == identity["sub"] for saved in self.state["accounts"].values())
                label = identity.get("email") or identity.get("name") or "ChatGPT"
                profile = {"subject": identity["sub"], "label": f"{str(label)[:200]} · {client_id[-6:]}",
                           "credentials": credentials, "model": previous["model"] if previous else "", "connection": uuid4().hex}
                disable_external()
                self._save({**self.state, "active": client_id, "accounts": {**self.state["accounts"], client_id: profile}})
            except ChatGPTConnectionError:
                return "ineligible"
            except httpx.HTTPStatusError as error:
                return "unavailable" if error.response.status_code in {401, 403} else "failed"
            except (OSError, httpx.HTTPError, jwt.PyJWTError, KeyError, TypeError, ValueError, AttributeError):
                return "failed"
            return "first" if first else "connected"

    async def _access_locked(self) -> str:
        profile = self.active()
        if not profile or not profile.get("credentials"):
            raise ChatGPTConnectionError("외부 GPT 설정에서 ChatGPT 계정에 연결해 주세요.")
        credentials = profile["credentials"]
        if credentials["expires_at"] <= time.time() + 60:
            client_id = self.state["active"]
            try:
                token = await self._exchange(grant_type="refresh_token", client_id=client_id, refresh_token=credentials["refresh_token"])
                credentials = self._credentials(token, credentials)
                self._save({**self.state, "accounts": {**self.state["accounts"], client_id: {**profile, "credentials": credentials}}})
            except (OSError, httpx.HTTPError, TypeError, ValueError, KeyError, AttributeError):
                raise ChatGPTConnectionError("ChatGPT 연결을 갱신하지 못했습니다. 연결을 확인하거나 다시 로그인해 주세요.") from None
        return credentials["access_token"]

    async def access_token(self, expected: str, model: str) -> str:
        async with self.lock:
            profile = self.active()
            if not profile or profile["connection"] != expected or profile["model"] != model:
                raise ChatGPTConnectionError("ChatGPT 계정 또는 모델이 변경되었습니다. 요청을 다시 미리 봐 주세요.")
            return await self._access_locked()

    async def models(self, select: str | None = None) -> list[dict]:
        async with self.lock:
            key = await self._access_locked()
            try:
                response = await self._request("GET", RESOURCE + "/models", headers={"Authorization": f"Bearer {key}"})
                choices = [{"id": entry["slug"], "label": str(entry.get("display_name") or entry["slug"])[:150]}
                           for entry in response.json()["models"] if entry.get("visibility") == "list"
                           and isinstance(entry.get("slug"), str) and MODEL_ID.fullmatch(entry["slug"])]
            except (httpx.HTTPError, TypeError, ValueError, KeyError, AttributeError):
                raise ChatGPTConnectionError("계정의 모델 목록을 불러오지 못했습니다. 연결을 확인해 주세요.") from None
            profile, client_id = self.active(), self.state["active"]
            permitted = {entry["id"] for entry in choices}
            if select is not None and select not in permitted:
                raise ChatGPTConnectionError("이 ChatGPT 계정에서 선택할 수 없는 모델입니다.")
            selected = select if select is not None else (profile["model"] if profile["model"] in permitted else (choices[0]["id"] if choices else ""))
            if selected != profile["model"]:
                self._save({**self.state, "accounts": {**self.state["accounts"], client_id: {**profile, "model": selected}}})
            return choices

    async def disconnect(self, disable_external) -> bool:
        async with self.lock:
            self.pending = None
            profile, client_id = self.active(), self.state["active"]
            if not profile:
                return True
            disable_external()
            refresh = profile["credentials"]["refresh_token"]
            revoked = False
            try:
                for attempt in range(2):
                    try:
                        await self._request("POST", OAUTH_ROOT + "/oauth/revoke", data={
                            "token": refresh, "token_type_hint": "refresh_token", "client_id": client_id})
                        revoked = True
                        break
                    except httpx.HTTPStatusError as error:
                        if error.response.status_code < 500:
                            break
                    except httpx.HTTPError:
                        pass
                    if attempt == 0:
                        await asyncio.sleep(0.3)
            finally:
                self._save({**self.state, "active": None, "accounts": {**self.state["accounts"], client_id: {**profile, "credentials": None}}})
            return revoked

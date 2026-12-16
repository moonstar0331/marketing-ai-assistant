import argparse
import asyncio
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit
import venv
import webbrowser


ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"


def setup_python():
    if sys.version_info < (3, 13):
        raise RuntimeError("Python 3.13 or newer is required.")
    python = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        print("Creating .venv...", flush=True)
        venv.create(VENV, with_pip=True)

    stamp = VENV / ".marketing-ai-dependencies"
    expected = sha256((ROOT / "backend/pyproject.toml").read_bytes()).hexdigest()
    if not stamp.is_file() or stamp.read_text(encoding="utf-8") != expected:
        print("Installing Python dependencies...", flush=True)
        subprocess.run(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", "-e", "./backend[local]"],
            env={**os.environ, "PIP_NO_CACHE_DIR": "1"},
            check=True,
        )
        stamp.write_text(expected, encoding="utf-8")
    return python


def local_settings():
    from dotenv import load_dotenv

    from app.config import Settings

    env_file = ROOT / ".env"
    try:
        with env_file.open("xb") as destination:
            destination.write((ROOT / ".env.example").read_bytes())
    except FileExistsError:
        pass
    load_dotenv(env_file, encoding="utf-8-sig", override=True)

    port = os.environ.get("APP_LOCAL_PORT", "8766")
    os.environ["APP_ORIGIN"] = f"http://127.0.0.1:{port}"
    os.environ.setdefault("APP_DATA_DIR", "tmp/local-demo-data")
    os.environ.setdefault("APP_STATIC_DIR", "frontend/dist")
    os.environ.setdefault("APP_OLLAMA_URL", "http://127.0.0.1:11434")
    return Settings.from_environment()


def build_frontend():
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if npm is None:
        raise RuntimeError("Install Node.js 22 to build the browser interface.")
    print("Building the browser interface...", flush=True)
    subprocess.run([npm, "ci", "--cache", "../.npm-cache", "--no-audit", "--no-fund"], cwd=ROOT / "frontend", check=True)
    subprocess.run([npm, "run", "build"], cwd=ROOT / "frontend", check=True)


def serve(settings, open_browser):
    import uvicorn

    from app.api.sessions import Sessions
    from app.db.workspace import Workspace

    class LocalServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started and open_browser:
                ticket = Sessions(Workspace(settings.data_dir).database).issue_ticket()
                url = f"{settings.origin}/#ticket={ticket}"
                try:
                    opened = await asyncio.to_thread(webbrowser.open, url)
                except webbrowser.Error:
                    opened = False
                if not opened:
                    print(f"Open this address in a browser on this PC: {url}", flush=True)

    address = urlsplit(settings.origin)
    config = uvicorn.Config("app.main:app", host=address.hostname, port=address.port, proxy_headers=False)
    server = LocalServer(config)
    server.run()
    return 0 if server.started else 1


def main():
    parser = argparse.ArgumentParser(description="Start the marketing workspace directly on this PC")
    parser.add_argument("--build", action="store_true", help="Rebuild the browser interface")
    parser.add_argument("--no-browser", action="store_true", help="Start without opening a browser")
    args = parser.parse_args()
    os.chdir(ROOT)

    try:
        python = setup_python()
        if Path(sys.prefix).resolve() != VENV.resolve():
            return subprocess.call([str(python), str(Path(__file__).resolve()), *sys.argv[1:]])

        settings = local_settings()
        if args.build or not (settings.static_dir / "index.html").is_file():
            build_frontend()
        return serve(settings, not args.no_browser)
    except subprocess.CalledProcessError as error:
        print(f"Setup failed (exit code {error.returncode}). Check the command output above.", file=sys.stderr)
        return error.returncode
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Could not start the local app: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

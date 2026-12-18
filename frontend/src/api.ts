export type RequestApi = <T>(path: string, init?: RequestInit) => Promise<T>;

export function campaignApi(id: string) {
  return `/api/campaigns/${encodeURIComponent(id)}`;
}

export function campaignLink(id: string, parameters = new URLSearchParams()) {
  const query = parameters.toString();
  return `/campaigns/${encodeURIComponent(id)}${query ? `?${query}` : ''}`;
}

export function quickLink(id?: string, parameters = new URLSearchParams()) {
  const query = parameters.toString();
  return `/quick${id ? `/${encodeURIComponent(id)}` : ''}${query ? `?${query}` : ''}`;
}

export function editorLink(id: string, quick: boolean, parameters = new URLSearchParams()) {
  const query = new URLSearchParams(parameters);
  query.set(quick ? 'tool' : 'tab', quick ? 'edit' : 'content');
  return quick ? quickLink(id, query) : campaignLink(id, query);
}

export function jsonRequest(method: string, data: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) };
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : '요청을 처리하지 못했습니다.';
}

export async function localResponse(csrfToken: string, path: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  if (init?.method && init.method !== 'GET') headers.set('X-CSRF-Token', csrfToken);
  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const message = typeof body.detail === 'string' && /[가-힣]/.test(body.detail)
      ? body.detail
      : response.status === 401 ? '브라우저 연결이 만료되었습니다. 실행 스크립트로 다시 열어 주세요.'
        : '요청을 처리하지 못했습니다. 입력과 실행 상태를 확인해 주세요.';
    throw new Error(message);
  }
  return response;
}

export function localApi(csrfToken: string): RequestApi {
  return async <T,>(path: string, init?: RequestInit) => {
    const response = await localResponse(csrfToken, path, init);
    if (response.status === 204) return undefined as T;
    if (response.headers.has('Content-Disposition')) return await response.blob() as T;
    return await response.json() as T;
  };
}

export type Campaign = {
  id: string; title: string; book_title: string; edition: string; release_date: string | null;
  deadline: string | null; notes: string; last_opened: string | null; created_at: string;
  is_demo: 0 | 1; ads_enabled: 0 | 1;
};

export type Version = {
  id: string; document_id: string; filename: string; format: string; version: number; edition: string;
  approved: boolean; active: boolean; status: string;
  progress: { pending: number; completed: number; failed: number };
  failures?: Record<string, number>;
};

export type DocumentSummary = { id: string; title: string; versions: Version[] };
export type IndexStatus = { model: string; total: number; embedded: number; unavailable: boolean };

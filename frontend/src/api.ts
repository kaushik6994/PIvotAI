import type {
  Activity,
  AIConnection,
  DocumentRecord,
  Library,
  Policy,
  PolicyPreview,
  SearchResponse,
  Settings,
  Suggestion,
} from './types';

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}
export function setAccessKey(key: string) {
  if (key) sessionStorage.setItem('pivot-access-key', key);
  else sessionStorage.removeItem('pivot-access-key');
}
export function getAccessKey() {
  return sessionStorage.getItem('pivot-access-key') || '';
}
async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (getAccessKey()) headers.set('X-API-Key', getAccessKey());
  if (options.body && !(options.body instanceof FormData))
    headers.set('Content-Type', 'application/json');
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { ...options, headers });
  } catch {
    throw new ApiError('Cannot reach the server. Check that the API is running and try again.', 0);
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const message =
      typeof data.detail === 'string'
        ? data.detail
        : Array.isArray(data.detail)
          ? data.detail.map((x: { msg: string }) => x.msg).join('; ')
          : `Request failed (${response.status}).`;
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
const json = (data: unknown) => JSON.stringify(data);
export const api = {
  settings: () => request<Settings>('/settings'),
  checkAIConnection: () => request<AIConnection>('/settings/ai/check', { method: 'POST' }),
  policy: () => request<Policy>('/policy'),
  savePolicy: (policy: Pick<Policy, 'name' | 'threshold' | 'rules'>) =>
    request<Policy>('/policy', { method: 'PUT', body: json(policy) }),
  previewRulebookUpload: (file: File) => {
    const body = new FormData();
    body.append('file', file);
    return request<PolicyPreview>('/policy/preview-upload', { method: 'POST', body });
  },
  previewRulebookText: (text: string) =>
    request<PolicyPreview>('/policy/preview-text', { method: 'POST', body: json({ text }) }),
  activateRulebook: (draft_id: string) =>
    request<Policy>('/policy/activate', { method: 'POST', body: json({ draft_id }) }),
  documents: () => request<DocumentRecord[]>('/documents'),
  document: (id: string) => request<DocumentRecord>(`/documents/${id}`),
  create: (title: string, text: string) =>
    request<DocumentRecord>('/documents', { method: 'POST', body: json({ title, text }) }),
  upload: (file: File) => {
    const body = new FormData();
    body.append('file', file);
    return request<DocumentRecord>('/documents/upload', { method: 'POST', body });
  },
  update: (id: string, text: string, title?: string) =>
    request<DocumentRecord>(`/documents/${id}`, { method: 'PATCH', body: json({ text, title }) }),
  remove: (id: string) => request<void>(`/documents/${id}`, { method: 'DELETE' }),
  evaluate: (id: string) =>
    request<DocumentRecord>(`/documents/${id}/evaluate`, { method: 'POST' }),
  suggest: (id: string, use_ai = true) =>
    request<Suggestion>(`/documents/${id}/suggest-fixes`, {
      method: 'POST',
      body: json({ use_ai }),
    }),
  ingest: (id: string) => request<DocumentRecord>(`/documents/${id}/ingest`, { method: 'POST' }),
  demo: () => request<DocumentRecord>('/demo', { method: 'POST' }),
  library: () => request<Library>('/library'),
  search: (query: string, limit = 5) =>
    request<SearchResponse>('/search', { method: 'POST', body: json({ query, limit }) }),
  activity: () => request<Activity[]>('/activity'),
};

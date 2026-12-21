import { API_BASE } from '@/lib/apiBase';

export type ArticleStatus = 'draft' | 'pending' | 'rejected' | 'approved';

export interface ArticleAuthor {
  id: string;
  username: string;
  expert_title: string | null;
}

export interface ArticleRevision {
  id: string;
  title: string;
  summary: string;
  body_md: string;
  tags: string[];
  refs: { title: string; url: string }[];
  status: ArticleStatus;
  reject_reason: string | null;
  submitted_at: string | null;
  reviewed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ArticleCard {
  id: string;
  author: ArticleAuthor | null;
  published_at: string | null;
  created_at: string;
  updated_at: string;
  title: string;
  summary: string;
  tags: string[];
  open_status: ArticleStatus | null;
}

export interface ArticleDetail {
  id: string;
  author: ArticleAuthor | null;
  published_at: string | null;
  created_at: string;
  updated_at: string;
  public_revision: ArticleRevision | null;
  open_revision: ArticleRevision | null;
}

export interface ArticleCreateBody {
  title: string;
  summary: string;
  body_md: string;
  tags: string[];
  refs: { title: string; url: string }[];
  publish: boolean;
}

export interface ArticleUpdateBody {
  title?: string;
  summary?: string;
  body_md?: string;
  tags?: string[];
  refs?: { title: string; url: string }[];
}

export type ArticleAction = 'publish' | 'unpublish' | 'approve' | 'reject';

async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...init.headers },
  });
  if (res.status === 401) {
    const refresh = await fetch(`${API_BASE}/auth/refresh`, {
      method: 'POST', credentials: 'include',
    });
    if (refresh.ok) {
      return fetch(`${API_BASE}${path}`, {
        ...init, credentials: 'include',
        headers: { 'Content-Type': 'application/json', ...init.headers },
      });
    }
  }
  return res;
}

export const articlesApi = {
  list: (): Promise<Response> =>
    apiFetch('/articles'),

  get: (id: string): Promise<Response> =>
    apiFetch(`/articles/${id}`),

  create: (body: ArticleCreateBody): Promise<Response> =>
    apiFetch('/articles', { method: 'POST', body: JSON.stringify(body) }),

  update: (id: string, body: ArticleUpdateBody): Promise<Response> =>
    apiFetch(`/articles/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  action: (id: string, action: ArticleAction, reason?: string): Promise<Response> =>
    apiFetch(`/articles/${id}/action`, {
      method: 'POST',
      body: JSON.stringify({ action, reason }),
    }),

  delete: (id: string): Promise<Response> =>
    apiFetch(`/articles/${id}`, { method: 'DELETE' }),
};

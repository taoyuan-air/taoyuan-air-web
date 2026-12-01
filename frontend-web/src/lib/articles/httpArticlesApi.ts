'use client';

import { API_BASE } from '../apiBase';
import { ArticlesApiError } from './articlesApi';
import type { ArticlesApi } from './articlesApi';
import type {
  Article, ArticleContent, ArticleTag, PublicArticle,
  PublicArticleListItem, ReviewQueueItem, ReportQueueItem,
  ReportReason, Page,
} from './types';

async function apiFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...options.headers },
  });

  // 自動 refresh（沿用 api-client.ts 的機制）
  if (res.status === 401) {
    const refreshRes = await fetch(`${API_BASE}/auth/refresh`, {
      method: 'POST',
      credentials: 'include',
    });
    if (refreshRes.ok) {
      return apiFetch(path, options);
    }
  }

  return res;
}

async function throwIfError(res: Response): Promise<void> {
  if (res.ok) return;
  let detail: { code?: string; message?: string; retry_after_seconds?: number; field_errors?: Record<string, string> } = {};
  try {
    const body = await res.json();
    detail = body.detail ?? body;
  } catch {
    // ignore parse error
  }
  throw new ArticlesApiError(
    res.status,
    detail.code ?? 'UNKNOWN',
    detail.message ?? '操作失敗',
    {
      retryAfterSeconds: detail.retry_after_seconds,
      fieldErrors: detail.field_errors,
    },
  );
}

async function fetchJson<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await apiFetch(path, options);
  await throwIfError(res);
  return res.json();
}

export const httpArticlesApi: ArticlesApi = {
  // ── 讀者 ────────────────────────────────────────────────────────────────────

  async listPublished({ page = 1, pageSize = 10, tag, q } = {}) {
    const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (tag) params.set('tag', tag);
    if (q) params.set('q', q);
    return fetchJson<Page<PublicArticleListItem>>(`/articles?${params}`);
  },

  async getPublished(id) {
    return fetchJson<PublicArticle>(`/articles/${id}`);
  },

  // ── 作者 ────────────────────────────────────────────────────────────────────

  async listMine() {
    return fetchJson<Article[]>('/articles/mine');
  },

  async getMine(id) {
    return fetchJson<Article>(`/articles/${id}/mine`);
  },

  async createDraft(content) {
    return fetchJson<Article>('/articles', {
      method: 'POST',
      body: JSON.stringify(content),
    });
  },

  async saveRevision(articleId, content) {
    return fetchJson<Article>(`/articles/${articleId}/revision`, {
      method: 'PUT',
      body: JSON.stringify(content),
    });
  },

  async submit(articleId) {
    return fetchJson<Article>(`/articles/${articleId}/submit`, { method: 'POST' });
  },

  async withdraw(articleId) {
    return fetchJson<Article>(`/articles/${articleId}/withdraw`, { method: 'POST' });
  },

  async discardRevision(articleId) {
    return fetchJson<Article | { deleted: true; article_id: string }>(
      `/articles/${articleId}/revision`,
      { method: 'DELETE' },
    );
  },

  async deleteArticle(articleId) {
    const res = await apiFetch(`/articles/${articleId}`, { method: 'DELETE' });
    await throwIfError(res);
  },

  async getSubmitCooldown() {
    const data = await fetchJson<{ retry_after_seconds: number }>('/articles/submit-cooldown');
    return { retryAfterSeconds: data.retry_after_seconds };
  },

  // ── 檢舉 ────────────────────────────────────────────────────────────────────

  async report(articleId, input) {
    const res = await apiFetch(`/articles/${articleId}/reports`, {
      method: 'POST',
      body: JSON.stringify(input),
    });
    await throwIfError(res);
  },

  // ── 審核員 ──────────────────────────────────────────────────────────────────

  async listPendingRevisions() {
    return fetchJson<ReviewQueueItem[]>('/review/revisions');
  },

  async approve(revisionId) {
    const res = await apiFetch(`/review/revisions/${revisionId}/approve`, { method: 'POST' });
    await throwIfError(res);
  },

  async reject(revisionId, reason) {
    const res = await apiFetch(`/review/revisions/${revisionId}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
    await throwIfError(res);
  },

  async removeArticle(articleId, reason) {
    const res = await apiFetch(`/articles/${articleId}/remove`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
    await throwIfError(res);
  },

  async restoreArticle(articleId) {
    const res = await apiFetch(`/articles/${articleId}/restore`, { method: 'POST' });
    await throwIfError(res);
  },

  async listReports({ status = 'open' } = {}) {
    return fetchJson<ReportQueueItem[]>(`/review/reports?status=${status}`);
  },

  async dismissReport(reportId, note) {
    const res = await apiFetch(`/review/reports/${reportId}/dismiss`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    });
    await throwIfError(res);
  },

  async resolveReport(reportId, note, removeArticle = false) {
    const res = await apiFetch(`/review/reports/${reportId}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ note, remove_article: removeArticle }),
    });
    await throwIfError(res);
  },
};

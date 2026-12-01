import type {
  Article, ArticleContent, ArticleTag, PublicArticle,
  PublicArticleListItem, ReviewQueueItem, ReportQueueItem,
  ReportReason, Page,
} from './types';

export type { ArticlesErrorCode } from './errorMessages';

export class ArticlesApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public extra?: { retryAfterSeconds?: number; fieldErrors?: Record<string, string> },
  ) {
    super(message);
    this.name = 'ArticlesApiError';
  }
}

export interface ArticlesApi {
  // 讀者
  listPublished(q: {
    page?: number; pageSize?: number; tag?: ArticleTag; q?: string;
  }): Promise<Page<PublicArticleListItem>>;
  getPublished(id: string): Promise<PublicArticle>;

  // 作者
  listMine(): Promise<Article[]>;
  getMine(id: string): Promise<Article>;
  createDraft(content: ArticleContent): Promise<Article>;
  saveRevision(articleId: string, content: ArticleContent): Promise<Article>;
  submit(articleId: string): Promise<Article>;
  withdraw(articleId: string): Promise<Article>;
  discardRevision(articleId: string): Promise<Article | { deleted: true; article_id: string }>;
  deleteArticle(articleId: string): Promise<void>;
  getSubmitCooldown(): Promise<{ retryAfterSeconds: number }>;

  // 檢舉
  report(articleId: string, input: { reason: ReportReason; detail?: string }): Promise<void>;

  // 審核員
  listPendingRevisions(): Promise<ReviewQueueItem[]>;
  approve(revisionId: string): Promise<void>;
  reject(revisionId: string, reason: string): Promise<void>;
  removeArticle(articleId: string, reason: string): Promise<void>;
  restoreArticle(articleId: string): Promise<void>;
  listReports(q: { status?: 'open' | 'resolved' | 'dismissed' }): Promise<ReportQueueItem[]>;
  dismissReport(reportId: string, note?: string): Promise<void>;
  resolveReport(reportId: string, note?: string, removeArticle?: boolean): Promise<void>;
}

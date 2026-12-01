export type ArticleTag =
  | '空氣污染基礎' | 'AQI與標準' | '污染來源' | '防護與生活' | '法規政策' | '研究新知';

export const ARTICLE_TAGS: ArticleTag[] = [
  '空氣污染基礎', 'AQI與標準', '污染來源', '防護與生活', '法規政策', '研究新知',
];

export interface ArticleReference {
  title: string;
  url: string;
}

export interface ArticleContent {
  title: string;
  summary: string;
  body_md: string;
  tags: ArticleTag[];
  refs: ArticleReference[];
}

export interface AuthorInfo {
  id: string | null;
  username: string;
  expert_title?: string | null;
}

export type RevisionStatus = 'draft' | 'pending' | 'rejected';

export interface ArticleRevision {
  id: string;
  article_id: string;
  title: string;
  summary: string;
  body_md: string;
  tags: ArticleTag[];
  refs: ArticleReference[];
  status: RevisionStatus;
  reject_reason?: string | null;
  submitted_at?: string | null;
  updated_at: string;
}

export interface Article {
  id: string;
  author: AuthorInfo;
  created_at: string;
  published_at?: string | null;
  public_content: ArticleContent | null;
  public_revision_id?: string | null;
  open_revision: ArticleRevision | null;
  removed: null | { at: string; by: string | null; reason: string };
}

export type AuthorFacingStatus =
  | 'draft' | 'pending' | 'rejected' | 'published'
  | 'published_with_pending' | 'published_with_draft' | 'published_with_rejected' | 'removed';

export function getAuthorFacingStatus(article: Article): AuthorFacingStatus {
  if (article.removed) return 'removed';
  if (!article.public_content) {
    return (article.open_revision?.status ?? 'draft') as AuthorFacingStatus;
  }
  if (!article.open_revision) return 'published';
  return `published_with_${article.open_revision.status}` as AuthorFacingStatus;
}

export type ReportReason =
  | 'misinformation' | 'medical_advice' | 'spam' | 'offensive' | 'copyright' | 'other';

export const REPORT_REASON_LABEL: Record<ReportReason, string> = {
  misinformation: '內容疑似不實',
  medical_advice: '含診斷或醫療建議',
  spam: '廣告或垃圾內容',
  offensive: '不當或攻擊性內容',
  copyright: '疑似侵害著作權',
  other: '其他',
};

export interface PublicArticleListItem {
  id: string;
  title: string;
  summary: string;
  tags: ArticleTag[];
  author: AuthorInfo;
  published_at: string;
}

export interface PublicArticle extends PublicArticleListItem {
  body_md: string;
  refs: ArticleReference[];
}

export interface ReviewQueueItem {
  revision: ArticleRevision;
  article: { id: string; author: AuthorInfo; public_content: ArticleContent | null };
  is_update: boolean;
}

export interface ArticleReport {
  id: string;
  article_id: string;
  reporter_id: string | null;
  reason: ReportReason;
  detail?: string;
  status: 'open' | 'resolved' | 'dismissed';
  handled_by?: string | null;
  handled_at?: string | null;
  resolution_note?: string | null;
  created_at: string;
}

export interface ReportQueueItem {
  report: ArticleReport;
  article: PublicArticleListItem | { id: string; title: string; removed: true };
  report_count_for_article: number;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

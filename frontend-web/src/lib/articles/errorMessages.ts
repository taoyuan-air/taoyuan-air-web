export type ArticlesErrorCode =
  | 'VALIDATION_ERROR' | 'NOT_FOUND' | 'FORBIDDEN' | 'RATE_LIMITED'
  | 'EMAIL_NOT_VERIFIED' | 'INVALID_STATE' | 'ALREADY_REPORTED'
  | 'SELF_REVIEW_FORBIDDEN' | 'INVALID_TOKEN' | 'LAST_ADMIN';

export const ERROR_MESSAGES: Record<ArticlesErrorCode, string> = {
  VALIDATION_ERROR: '請修正標示的欄位',
  NOT_FOUND: '找不到這篇文章',
  FORBIDDEN: '您沒有執行此操作的權限',
  RATE_LIMITED: '送審過於頻繁，請稍後再試',
  EMAIL_NOT_VERIFIED: '需先完成電子信箱驗證',
  INVALID_STATE: '目前狀態無法執行此操作，請重新整理',
  ALREADY_REPORTED: '您已檢舉過此文章',
  SELF_REVIEW_FORBIDDEN: '不可審核自己的文章',
  INVALID_TOKEN: '驗證連結無效或已過期',
  LAST_ADMIN: '系統至少需保留一位管理員',
};

export function getErrorMessage(code: string, fallback?: string): string {
  return ERROR_MESSAGES[code as ArticlesErrorCode] ?? fallback ?? '操作失敗，請稍後再試';
}

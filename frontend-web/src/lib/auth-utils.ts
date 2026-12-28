/** 角色只剩 admin；舊資料可能還有 user／moderator，但它們沒有任何權限，也無法登入 */
export type UserRole = 'user' | 'moderator' | 'admin';

export interface UserProfile {
  id: string;
  username: string;
  email: string;
  role: UserRole;
  two_factor_enabled: boolean;
  email_verified_at: string | null;
  created_at: string;
  password_changed_at: string;
  /** 一般民眾不再有帳號，健康頁的敏感族群設定改為畫面上切換；保留欄位相容舊資料 */
  sensitivity?: string;
}

export interface AuthFeatures {
  registration_open: boolean;
  /** 忘記密碼、email 驗證是否可用（SMTP 已設定） */
  mail_enabled: boolean;
  two_factor_available: boolean;
}

export function isAdmin(user: UserProfile | null | undefined): boolean {
  return user?.role === 'admin';
}

export function canEditArticles(user: UserProfile | null | undefined): boolean {
  return isAdmin(user);
}

/** 只接受站內相對路徑，避免 ?next= 被拿來導向外部網站 */
export function safeNextPath(next: string | null | undefined, fallback = '/dashboard'): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) return fallback;
  return next;
}

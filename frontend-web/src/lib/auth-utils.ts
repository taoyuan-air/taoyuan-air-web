export type UserRole = 'user' | 'moderator' | 'admin';

export function canEditArticles(user: UserProfile | null): boolean {
  return user?.role === 'moderator' || user?.role === 'admin';
}

export interface UserProfile {
  id: string;
  username: string;
  email: string;
  role: UserRole;
  birth_date: Date | null;
  gender: string | null;
  default_district: string | null;
  sensitivity: string;
  /** @deprecated */
  has_respiratory?: boolean;
  /** @deprecated */
  has_elderly?: boolean;
  /** @deprecated */
  has_child?: boolean;
  two_factor_enabled: boolean;
  notif_pm25: boolean;
  notif_aqi: boolean;
  notif_health: boolean;
  notif_system: boolean;
  created_at: string;
  password_changed_at: string;
}

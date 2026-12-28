import { API_BASE } from './apiBase';

// 這些端點回 401 代表「帳密／驗證碼／token 錯誤」，不需要嘗試 refresh
const NO_REFRESH_PATHS = new Set([
  '/auth/login',
  '/auth/login/2fa',
  '/auth/refresh',
  '/auth/features',
  '/auth/password/forgot',
  '/auth/password/reset',
  '/auth/email/verify',
]);

async function apiFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...options.headers },
  });
  if (res.status === 401 && !NO_REFRESH_PATHS.has(path)) {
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

const post = (path: string, data?: unknown) =>
  apiFetch(path, { method: 'POST', body: data === undefined ? undefined : JSON.stringify(data) });

/** 只有管理員有帳號；一般民眾不需要登入。API 說明見 backend/ADMIN_AUTH.md */
export const authApi = {
  features: () => apiFetch('/auth/features'),
  login: (data: { email: string; password: string }) => post('/auth/login', data),
  loginTwoFactor: (data: { challenge_token: string; code: string }) => post('/auth/login/2fa', data),
  logout: () => post('/auth/logout'),
  me: () => apiFetch('/auth/me'),

  twoFactorSetup: (password: string) => post('/auth/2fa/setup', { password }),
  twoFactorEnable: (code: string) => post('/auth/2fa/enable', { code }),
  twoFactorDisable: (password: string, code: string) => post('/auth/2fa/disable', { password, code }),

  forgotPassword: (email: string) => post('/auth/password/forgot', { email }),
  resetPassword: (data: { token: string; new_password: string; new_password_confirm: string }) =>
    post('/auth/password/reset', data),
  requestEmailVerification: () => post('/auth/email/verify-request'),
  verifyEmail: (token: string) => post('/auth/email/verify', { token }),

  updateSecurity: (data: { current_password: string; new_password: string }) =>
    apiFetch('/users/me/security', { method: 'PATCH', body: JSON.stringify(data) }),
  updateProfile: (data: { username?: string; email?: string }) =>
    apiFetch('/users/me/profile', { method: 'PATCH', body: JSON.stringify(data) }),
};

/** 把 FastAPI 的錯誤（字串或驗證錯誤陣列）轉成一段可以顯示的中文訊息 */
export async function readApiError(res: Response, fallback: string): Promise<string> {
  const data = await res.json().catch(() => ({}));
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : ''))
      .map((m) => m.replace(/^Value error, /, ''))
      .filter(Boolean);
    if (msgs.length) return msgs.join('；');
  }
  if (res.status === 429) return '嘗試次數過多，請稍後再試';
  return fallback;
}

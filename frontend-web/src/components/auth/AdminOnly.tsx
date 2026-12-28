'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Lock } from 'lucide-react';
import { useAuth } from '@/lib/auth-context';
import { C } from '@shared/constants/theme';

/**
 * AdminOnly — 只給管理員看的頁面或區塊（IOP、資料下載、帳號設定）。
 *
 * 一般民眾不需要帳號；這裡只擋管理員專用的內容。
 * - 管理員：顯示 children
 * - 其他人：children 完全不渲染（不打任何管理員 API），改顯示提示
 *   - variant="page"：整頁置中的提示卡
 *   - variant="section"：嵌在頁面中的提示區塊
 *   - variant="hidden"：什麼都不顯示（例如下載按鈕）
 */
export function AdminOnly({
  children,
  variant = 'page',
  title,
}: {
  children: React.ReactNode;
  variant?: 'page' | 'section' | 'hidden';
  title?: string;
}) {
  const { isAdmin, loading } = useAuth();
  const pathname = usePathname();

  if (isAdmin) return <>{children}</>;
  if (variant === 'hidden') return null;

  if (loading) {
    return variant === 'page' ? (
      <div style={{
        minHeight: 'calc(100vh - 80px)', display: 'flex', alignItems: 'center', justifyContent: 'center',
        background: 'var(--app-bg-gradient)',
      }}>
        <span style={{ fontSize: 14, color: C.hint, fontWeight: 600 }}>載入中…</span>
      </div>
    ) : null;
  }

  const loginHref = `/login?next=${encodeURIComponent(pathname || '/dashboard')}`;

  const card = (
    <div style={{
      backgroundColor: 'rgba(255, 255, 255, 0.94)',
      border: '1px solid rgba(72, 149, 236, 0.22)',
      borderRadius: 24,
      padding: variant === 'page' ? '44px 48px' : '32px 28px',
      textAlign: 'center',
      boxShadow: '0 12px 48px rgba(30, 58, 95, 0.12), 0 4px 16px rgba(72, 149, 236, 0.06)',
      maxWidth: 420,
      width: '85%',
      boxSizing: 'border-box',
    }}>
      <div style={{
        width: 52, height: 52, borderRadius: 16, backgroundColor: C.primaryAlpha,
        border: `1px solid ${C.primaryBorder}`, display: 'flex', alignItems: 'center',
        justifyContent: 'center', margin: '0 auto 16px',
      }}>
        <Lock size={22} color={C.primary} strokeWidth={2} />
      </div>
      <p style={{ fontSize: 17, fontWeight: 800, color: C.text, lineHeight: 1.6, margin: 0 }}>
        {title ?? '此功能僅限管理員使用'}
      </p>
      <p style={{ fontSize: 13, fontWeight: 500, color: C.muted, lineHeight: 1.6, margin: '8px 0 0' }}>
        網站其他功能都不需要登入。如需管理員帳號，請洽系統管理者。
      </p>
      <Link href={loginHref} style={{
        display: 'block', marginTop: 24, padding: '12px 0', borderRadius: 99,
        backgroundColor: C.primary, color: '#fff', fontSize: 15, fontWeight: 700, textDecoration: 'none',
      }}>
        管理員登入
      </Link>
    </div>
  );

  if (variant === 'section') {
    return <div style={{ display: 'flex', justifyContent: 'center', padding: '8px 0' }}>{card}</div>;
  }
  return (
    <div style={{
      minHeight: 'calc(100vh - 80px)', display: 'flex', alignItems: 'center', justifyContent: 'center',
      background: 'var(--app-bg-gradient)', padding: '20px 16px',
    }}>
      {card}
    </div>
  );
}

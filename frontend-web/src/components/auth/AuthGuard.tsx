'use client';

import Link from 'next/link';
import { Lock } from 'lucide-react';
import { useAuth } from '@/lib/auth-context';

/**
 * AuthGuard — 包裹需要登入才能使用的頁面。
 *
 * 行為：
 * - 已登入：正常顯示 children
 * - 未登入：只顯示登入提示卡；children 完全不渲染（不掛載元件、不打任何 API），
 *           頁面殼（TopNav）仍由 layout 提供
 * - 載入中：顯示 loading 佔位
 */
export function AuthGuard({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div style={{
        minHeight: 'calc(100vh - 80px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'var(--app-bg-gradient)',
      }}>
        <span style={{ fontSize: 14, color: '#7A9AC0', fontWeight: 600 }}>載入中…</span>
      </div>
    );
  }

  if (user) {
    return <>{children}</>;
  }

  // 未登入：不渲染 children，避免掛載頁面元件時觸發資料請求
  return (
    <div style={{
      minHeight: 'calc(100vh - 80px)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      background: 'var(--app-bg-gradient)',
      padding: '20px 16px',
    }}>
      <div style={{
        backgroundColor: 'rgba(255, 255, 255, 0.94)',
        border: '1px solid rgba(72, 149, 236, 0.22)',
        borderRadius: 24,
        padding: '44px 48px',
        textAlign: 'center',
        boxShadow: '0 12px 48px rgba(30, 58, 95, 0.20), 0 4px 16px rgba(72, 149, 236, 0.08)',
        maxWidth: 400,
        width: '85%',
      }}>
        <div style={{
          width: 52,
          height: 52,
          borderRadius: 16,
          backgroundColor: 'rgba(72, 149, 236, 0.10)',
          border: '1px solid rgba(72, 149, 236, 0.22)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          margin: '0 auto 16px',
        }}>
          <Lock size={22} color='#4895EC' strokeWidth={2} />
        </div>

        <p style={{ fontSize: 17, fontWeight: 800, color: '#0F1D3A', lineHeight: 1.6, margin: 0 }}>
          此功能需要登入才能使用
        </p>
        <p style={{ fontSize: 13, fontWeight: 500, color: '#4A6080', lineHeight: 1.6, margin: '8px 0 0' }}>
          登入後即可查看此頁面的資料與功能
        </p>

        <Link
          href='/login'
          style={{
            display: 'block',
            marginTop: 24,
            padding: '12px 0',
            borderRadius: 99,
            backgroundColor: '#4895EC',
            color: '#fff',
            fontSize: 15,
            fontWeight: 700,
            textDecoration: 'none',
          }}
        >
          前往登入
        </Link>

        <p style={{ fontSize: 13, color: '#7A9AC0', marginTop: 16, marginBottom: 0 }}>
          還沒有帳號？{' '}
          <Link href='/register' style={{ color: '#4895EC', fontWeight: 700, textDecoration: 'none' }}>
            立即註冊
          </Link>
        </p>
      </div>
    </div>
  );
}

'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useAuth } from '@/lib/auth-context';
import { AuthGuard } from '@/components/auth/AuthGuard';
import { C } from '@/components/articles/tokens';

function ArticlesNav() {
  const pathname = usePathname();
  const { can } = useAuth();

  const tabs = [
    { href: '/articles', label: '文章列表', exact: true },
    { href: '/articles/mine', label: '我的文章', exact: false },
    ...(can('article:review') || can('report:handle')
      ? [{ href: '/articles/review', label: '審核中心', exact: false }]
      : []),
  ];

  return (
    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
      {tabs.map(tab => {
        const active = tab.exact ? pathname === tab.href : pathname.startsWith(tab.href);
        return (
          <Link key={tab.href} href={tab.href} style={{
            display: 'flex', alignItems: 'center', gap: 7,
            padding: '8px 18px', borderRadius: 999, textDecoration: 'none',
            backgroundColor: active ? C.primaryAlpha : C.glass,
            border: `1px solid ${active ? C.primaryBorder : C.glassBorder}`,
            fontWeight: 700, fontSize: 13,
            color: active ? C.primary : C.hint,
            transition: 'all 0.15s',
          }}>
            <span style={{
              width: 6, height: 6, borderRadius: '50%',
              backgroundColor: active ? C.primary : 'rgba(30,58,95,0.30)',
            }} />
            {tab.label}
          </Link>
        );
      })}
    </div>
  );
}

export default function ArticlesLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthGuard>
      <div style={{ minHeight: '100vh', background: 'var(--app-bg-gradient)' }}>
        <div style={{
          maxWidth: 900, margin: '0 auto',
          padding: '32px 20px 80px',
          display: 'flex', flexDirection: 'column', gap: 24,
        }}>
          {/* 頁首 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10 }}>
              <div>
                <h1 style={{ fontSize: 24, fontWeight: 900, color: C.text, margin: 0 }}>
                  健康科普
                </h1>
                <p style={{ fontSize: 13, color: C.hint, margin: '4px 0 0' }}>
                  由使用者撰寫並經審核的空氣與健康知識文章
                </p>
              </div>
              <ArticlesNav />
            </div>
          </div>

          {/* 頁面內容 */}
          {children}
        </div>
      </div>
    </AuthGuard>
  );
}

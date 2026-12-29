'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import Image from 'next/image';
import { useState, useEffect } from 'react';
import { Menu, X, Settings, LogIn, LogOut } from 'lucide-react';
import { useAuth } from '@/lib/auth-context';

const navItems = [
  { href: '/dashboard',   label: '即時空品' },
  { href: '/map',         label: '互動地圖' },
  { href: '/explorer',    label: '測站列表' },
  { href: '/events',      label: '事件記錄' },
  { href: '/health',      label: '健康防護' },
];

export function TopNav() {
  const pathname = usePathname();
  const [scrolled, setScrolled] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { user, logout } = useAuth();
  const router = useRouter();

  const handleLogout = async () => {
    await logout();
    router.push('/dashboard');
  };

  useEffect(() => {
    let ticking = false;
    const onScroll = () => {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(() => {
        setScrolled(window.scrollY > 24);
        ticking = false;
      });
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  const isActive = (href: string) =>
    pathname === href || (href === '/dashboard' && pathname === '/');

  return (
    <>
      <nav className={`top-nav${scrolled ? ' scrolled' : ''}`}>
        <div className="top-nav-inner">
          {/* Logo */}
          <Link href="/dashboard" className="top-nav-logo">
            <span className="top-nav-logo-img">
              <Image
                src="https://res.cloudinary.com/da3bvump4/image/upload/v1777184942/logo-air_mb0ktq.webp"
                alt="Taoyuan Air Logo"
                width={42}
                height={42}
                style={{ objectFit: 'cover', width: '100%', height: '100%' }}
                unoptimized
              />
            </span>
            <span className="top-nav-logo-text">Taoyuan Air</span>
          </Link>

          {/* Desktop nav links */}
          <div className="top-nav-links">
            {navItems.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className={`top-nav-link${isActive(item.href) ? ' active' : ''}`}
              >
                <span className="top-nav-link-inner">{item.label}</span>
              </Link>
            ))}
          </div>

          {/* Right actions */}
          <div className="top-nav-actions">
            {user ? (
              <>
                <Link href="/settings" className="top-nav-action-btn" title="帳號設定" aria-label="帳號設定">
                  <Settings size={17} />
                </Link>
                <button
                  onClick={handleLogout}
                  className="top-nav-action-btn"
                  title="登出"
                  aria-label="登出"
                  style={{ cursor: 'pointer' }}
                >
                  <LogOut size={17} />
                </button>
              </>
            ) : (
              <Link
                href="/login"
                className="top-nav-login-btn"
                title="管理員登入（一般使用不需要登入）"
                style={{
                  display: 'flex', alignItems: 'center', gap: 6,
                  padding: '6px 12px', borderRadius: 99,
                  border: '1px solid rgba(122,154,192,0.35)',
                  background: 'transparent',
                  color: '#7A9AC0', fontSize: 12, fontWeight: 600,
                  textDecoration: 'none', transition: 'all 0.18s',
                }}
              >
                <LogIn size={14} />
                管理員登入
              </Link>
            )}
            <button
              className="top-nav-hamburger"
              aria-label={mobileOpen ? '關閉選單' : '開啟選單'}
              onClick={() => setMobileOpen(!mobileOpen)}
            >
              <Menu size={22} />
            </button>
          </div>
        </div>
      </nav>

      {/* Mobile overlay */}
      <div
        className={`mobile-overlay${mobileOpen ? ' visible' : ''}`}
        onClick={() => setMobileOpen(false)}
      />

      {/* Mobile slide-in panel */}
      <div className={`mobile-nav-panel${mobileOpen ? ' open' : ''}`}>
        <button
          className="mobile-nav-close"
          aria-label="關閉選單"
          onClick={() => setMobileOpen(false)}
        >
          <X size={28} />
        </button>

        {navItems.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className={`mobile-nav-link${isActive(item.href) ? ' active' : ''}`}
            onClick={() => setMobileOpen(false)}
          >
            {item.label}
          </Link>
        ))}

        <div className="mobile-nav-actions">
          {user ? (
            <>
              <Link href="/settings" className="top-nav-action-btn" title="帳號設定" onClick={() => setMobileOpen(false)}>
                <Settings size={17} />
              </Link>
              <button
                onClick={() => { setMobileOpen(false); handleLogout(); }}
                className="top-nav-action-btn"
                title="登出"
                aria-label="登出"
                style={{ cursor: 'pointer' }}
              >
                <LogOut size={17} />
              </button>
            </>
          ) : (
            <Link
              href="/login"
              className="top-nav-action-btn"
              onClick={() => setMobileOpen(false)}
              style={{ display: 'flex', alignItems: 'center', gap: 6 }}
            >
              <LogIn size={17} /> 管理員登入
            </Link>
          )}
        </div>
      </div>
    </>
  );
}

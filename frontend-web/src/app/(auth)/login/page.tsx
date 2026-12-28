'use client';

import React, { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useAuth } from '@/lib/auth-context';
import { safeNextPath } from '@/lib/auth-utils';
import {
  AuthShell, CodeField, Notice, PasswordField, PrimaryButton, TextField, linkStyle, mutedLinkStyle,
} from '@/components/auth/AuthUI';
import { C } from '@shared/constants/theme';

/**
 * 管理員登入（一般民眾不需要登入）
 * 1. email + 密碼
 * 2. 帳號有開兩步驟驗證時，再輸入手機 App 上的 6 位數驗證碼
 */
function LoginForm() {
  const { login, verifyTwoFactor, features, isAdmin } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const next = safeNextPath(searchParams.get('next'));

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [challengeToken, setChallengeToken] = useState<string | null>(null);
  const [code, setCode] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const finish = () => router.push(next);

  // 已經登入的管理員不需要再登入
  useEffect(() => {
    if (isAdmin) router.replace(next);
  }, [isAdmin, next, router]);

  const handlePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    const result = await login(email, password);
    setLoading(false);
    if (result.status === 'ok') return finish();
    if (result.status === 'two_factor') {
      setChallengeToken(result.challengeToken);
      setPassword('');
      return;
    }
    setError(result.error);
  };

  const handleCode = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!challengeToken) return;
    setError('');
    setLoading(true);
    const result = await verifyTwoFactor(challengeToken, code);
    setLoading(false);
    if (result.status === 'ok') return finish();
    setCode('');
    if (result.status === 'error') {
      setError(result.error);
      // challenge 過期就回到第一步
      if (result.error.includes('重新登入')) setChallengeToken(null);
    }
  };

  if (challengeToken) {
    return (
      <AuthShell title="兩步驟驗證" subtitle="請打開手機上的驗證器 App，輸入「Taoyuan Air」顯示的 6 位數驗證碼。">
        {error && <Notice>{error}</Notice>}
        <form onSubmit={handleCode} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <CodeField id="code" label="驗證碼" value={code} onChange={setCode} autoFocus />
          <PrimaryButton loading={loading} loadingText="驗證中…" disabled={code.length !== 6}>驗證並登入</PrimaryButton>
        </form>
        <p style={{ fontSize: 13, color: C.hint, textAlign: 'center', marginTop: 20 }}>
          <button
            type="button"
            onClick={() => { setChallengeToken(null); setCode(''); setError(''); }}
            style={{ ...mutedLinkStyle, background: 'none', border: 'none', cursor: 'pointer', fontSize: 13, padding: 0 }}
          >
            返回重新輸入帳號密碼
          </button>
        </p>
        <p style={{ fontSize: 12, color: C.hint, textAlign: 'center', marginTop: 8, lineHeight: 1.6 }}>
          手機遺失或無法取得驗證碼，請洽系統管理者協助重設。
        </p>
      </AuthShell>
    );
  }

  return (
    <AuthShell title="管理員登入" subtitle="網站所有公開資料都不需要登入。此登入僅供管理員使用 IOP 資料、資料下載與文章管理。">
      {error && <Notice>{error}</Notice>}
      <form onSubmit={handlePassword} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        <TextField
          id="email" label="電子郵件" type="email" autoComplete="username"
          value={email} onChange={(e) => setEmail(e.target.value)} required placeholder="your@email.com"
        />
        <PasswordField
          id="password" label="密碼" autoComplete="current-password"
          value={password} onChange={(e) => setPassword(e.target.value)} required placeholder="••••••••"
        />
        <PrimaryButton loading={loading} loadingText="登入中…">登入</PrimaryButton>
      </form>

      {features?.mail_enabled && (
        <p style={{ fontSize: 13, color: C.hint, textAlign: 'center', marginTop: 20 }}>
          <Link href="/forgot-password" style={linkStyle}>忘記密碼？</Link>
        </p>
      )}
      <p style={{ fontSize: 13, color: C.hint, textAlign: 'center', marginTop: 8 }}>
        <Link href="/dashboard" style={mutedLinkStyle}>回到首頁</Link>
      </p>
    </AuthShell>
  );
}

export default function LoginPage() {
  // useSearchParams 需要包在 Suspense 裡，靜態輸出才不會報錯
  return (
    <Suspense fallback={null}>
      <LoginForm />
    </Suspense>
  );
}

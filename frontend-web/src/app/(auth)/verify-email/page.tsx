'use client';

import React, { Suspense, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { authApi, readApiError } from '@/lib/api-client';
import { useAuth } from '@/lib/auth-context';
import { AuthShell, Notice, linkStyle } from '@/components/auth/AuthUI';

/** 信件裡的「驗證 email」連結：/verify-email?token=... ，打開就自動驗證 */
function VerifyEmail() {
  const token = useSearchParams().get('token') ?? '';
  const { refreshUser } = useAuth();
  const [state, setState] = useState<{ status: 'loading' | 'ok' | 'error'; message?: string }>(
    token ? { status: 'loading' } : { status: 'error', message: '連結不完整，請重新點選信件中的連結。' },
  );
  const started = useRef(false);

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true; // 開發模式下 effect 會跑兩次，token 只能用一次
    (async () => {
      try {
        const res = await authApi.verifyEmail(token);
        if (res.ok) {
          setState({ status: 'ok' });
          await refreshUser();
        } else {
          setState({ status: 'error', message: await readApiError(res, '連結無效或已過期，請到帳號設定重新寄送') });
        }
      } catch {
        setState({ status: 'error', message: '網路錯誤，請稍後再試' });
      }
    })();
  }, [token, refreshUser]);

  return (
    <AuthShell title="email 驗證">
      {state.status === 'loading' && <Notice kind="info">驗證中…</Notice>}
      {state.status === 'ok' && <Notice kind="success">email 已驗證完成。</Notice>}
      {state.status === 'error' && <Notice>{state.message}</Notice>}
      <p style={{ fontSize: 13, textAlign: 'center' }}>
        <Link href="/settings" style={linkStyle}>前往帳號設定</Link>
      </p>
    </AuthShell>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={null}>
      <VerifyEmail />
    </Suspense>
  );
}

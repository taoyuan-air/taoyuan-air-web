'use client';

import React, { Suspense, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { authApi, readApiError } from '@/lib/api-client';
import { AuthShell, Notice, PasswordField, PrimaryButton, linkStyle } from '@/components/auth/AuthUI';
import { C } from '@shared/constants/theme';

/** 信件裡的「重設密碼」連結：/reset-password?token=... */
function ResetPasswordForm() {
  const token = useSearchParams().get('token') ?? '';
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (password.length < 8) return setError('密碼至少需要 8 個字元');
    if (password !== confirm) return setError('兩次密碼輸入不一致');
    setLoading(true);
    try {
      const res = await authApi.resetPassword({ token, new_password: password, new_password_confirm: confirm });
      if (res.ok) setDone(true);
      else setError(await readApiError(res, '連結無效或已過期，請重新申請'));
    } catch {
      setError('網路錯誤，請稍後再試');
    } finally {
      setLoading(false);
    }
  };

  if (!token) {
    return (
      <AuthShell title="重設密碼">
        <Notice>連結不完整，請重新點選信件中的連結，或重新申請。</Notice>
        <p style={{ fontSize: 13, textAlign: 'center' }}><Link href="/forgot-password" style={linkStyle}>重新申請</Link></p>
      </AuthShell>
    );
  }

  return (
    <AuthShell title="重設密碼" subtitle="設定新的密碼。完成後所有裝置都需要重新登入，兩步驟驗證仍維持開啟。">
      {error && <Notice>{error}</Notice>}
      {done ? (
        <>
          <Notice kind="success">密碼已重設，請用新密碼登入。</Notice>
          <Link href="/login" style={{ ...linkStyle, display: 'block', textAlign: 'center' }}>前往登入</Link>
        </>
      ) : (
        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <PasswordField id="new-password" label="新密碼（至少 8 碼）" autoComplete="new-password"
            value={password} onChange={(e) => setPassword(e.target.value)} required minLength={8} />
          <PasswordField id="confirm-password" label="確認新密碼" autoComplete="new-password"
            value={confirm} onChange={(e) => setConfirm(e.target.value)} required minLength={8} />
          <PrimaryButton loading={loading} loadingText="處理中…">重設密碼</PrimaryButton>
        </form>
      )}
      <p style={{ fontSize: 13, color: C.hint, textAlign: 'center', marginTop: 20 }}>
        <Link href="/login" style={linkStyle}>回到登入</Link>
      </p>
    </AuthShell>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={null}>
      <ResetPasswordForm />
    </Suspense>
  );
}

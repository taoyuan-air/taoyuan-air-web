'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { authApi, readApiError } from '@/lib/api-client';
import { useAuth } from '@/lib/auth-context';
import { AuthShell, Notice, PrimaryButton, TextField, linkStyle } from '@/components/auth/AuthUI';
import { C } from '@shared/constants/theme';

export default function ForgotPasswordPage() {
  const { features, loading: authLoading } = useAuth();
  const [email, setEmail] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await authApi.forgotPassword(email);
      if (res.ok) {
        // 不論帳號是否存在，後端都回一樣的訊息
        setMessage((await res.json()).message ?? '如果這個 email 是管理員帳號，重設密碼的連結已寄出');
      } else {
        setError(await readApiError(res, '目前無法寄送，請稍後再試'));
      }
    } catch {
      setError('網路錯誤，請稍後再試');
    } finally {
      setLoading(false);
    }
  };

  const mailOff = !authLoading && features && !features.mail_enabled;

  return (
    <AuthShell title="忘記密碼" subtitle="輸入管理員帳號的 email，我們會寄送重設密碼的連結。">
      {mailOff && <Notice kind="info">寄信功能尚未設定，請洽系統管理者協助重設密碼。</Notice>}
      {error && <Notice>{error}</Notice>}
      {message ? (
        <Notice kind="success">{message}</Notice>
      ) : (
        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <TextField
            id="email" label="電子郵件" type="email" autoComplete="username"
            value={email} onChange={(e) => setEmail(e.target.value)} required placeholder="your@email.com"
          />
          <PrimaryButton loading={loading} loadingText="寄送中…" disabled={!!mailOff}>寄送重設連結</PrimaryButton>
        </form>
      )}
      <p style={{ fontSize: 13, color: C.hint, textAlign: 'center', marginTop: 20 }}>
        <Link href="/login" style={linkStyle}>回到登入</Link>
      </p>
    </AuthShell>
  );
}

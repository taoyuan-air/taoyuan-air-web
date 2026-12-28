'use client';

import React, { useState } from 'react';
import { useRouter } from 'next/navigation';
import { CheckCircle2, Copy, KeyRound, LogOut, Mail, Settings, ShieldCheck, ShieldOff, UserRound } from 'lucide-react';
import { useAuth } from '@/lib/auth-context';
import { authApi, readApiError } from '@/lib/api-client';
import { AdminOnly } from '@/components/auth/AdminOnly';
import { CodeField, Notice, PasswordField, PrimaryButton, TextField } from '@/components/auth/AuthUI';
import { C as _C } from '@shared/constants/theme';

/**
 * 管理員帳號設定（一般民眾沒有帳號，也就沒有設定頁）
 * - 基本資料：名稱、email、email 驗證（寄信功能設定好才顯示）
 * - 登入密碼
 * - 兩步驟驗證（手機 App 驗證碼）
 */

const C = { ..._C, coral: '#C4614A' };

const card: React.CSSProperties = {
  backgroundColor: C.glass,
  border: `1px solid ${C.glassBorder}`,
  borderRadius: 20,
  boxShadow: C.glassShadow,
  padding: 28,
  width: '100%',
  boxSizing: 'border-box',
};

function CardTitle({ Icon, title, desc }: { Icon: React.ElementType; title: string; desc?: string }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 20 }}>
      <div style={{
        width: 38, height: 38, borderRadius: 11, flexShrink: 0, backgroundColor: C.primaryAlpha,
        display: 'flex', alignItems: 'center', justifyContent: 'center',
      }}>
        <Icon size={17} color={C.primary} strokeWidth={2} />
      </div>
      <div>
        <h2 style={{ fontSize: 16, fontWeight: 800, color: C.text, margin: 0 }}>{title}</h2>
        {desc && <p style={{ fontSize: 12, color: C.hint, margin: '2px 0 0' }}>{desc}</p>}
      </div>
    </div>
  );
}

const formCol: React.CSSProperties = { display: 'flex', flexDirection: 'column', gap: 14 };
const smallBtn: React.CSSProperties = { marginTop: 4, padding: '10px 0', fontSize: 14 };

/* ─── 基本資料 ─────────────────────────────────────────────────── */
function ProfileCard() {
  const { user, features, refreshUser } = useAuth();
  const [username, setUsername] = useState(user?.username ?? '');
  const [email, setEmail] = useState(user?.email ?? '');
  const [msg, setMsg] = useState<{ kind: 'error' | 'success'; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [sending, setSending] = useState(false);

  if (!user) return null;
  const dirty = username.trim() !== user.username || email.trim() !== user.email;

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg(null);
    setSaving(true);
    try {
      const res = await authApi.updateProfile({ username: username.trim(), email: email.trim() });
      if (!res.ok) return setMsg({ kind: 'error', text: await readApiError(res, '儲存失敗') });
      await refreshUser();
      setMsg({ kind: 'success', text: email.trim() !== user.email ? '已儲存。email 已變更，需要重新驗證。' : '已儲存。' });
    } catch {
      setMsg({ kind: 'error', text: '網路錯誤，請稍後再試' });
    } finally {
      setSaving(false);
    }
  };

  const sendVerification = async () => {
    setMsg(null);
    setSending(true);
    try {
      const res = await authApi.requestEmailVerification();
      setMsg(res.ok
        ? { kind: 'success', text: `驗證信已寄到 ${user.email}，請在 24 小時內點信中的連結。` }
        : { kind: 'error', text: await readApiError(res, '寄送失敗') });
    } catch {
      setMsg({ kind: 'error', text: '網路錯誤，請稍後再試' });
    } finally {
      setSending(false);
    }
  };

  return (
    <section style={card}>
      <CardTitle Icon={UserRound} title="基本資料" desc="管理員名稱與聯絡 email" />
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      <form onSubmit={save} style={formCol}>
        <TextField id="username" label="名稱" value={username} onChange={(e) => setUsername(e.target.value)} required maxLength={50} />
        <TextField id="email" label="電子郵件" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        <PrimaryButton loading={saving} loadingText="儲存中…" disabled={!dirty} style={smallBtn}>儲存</PrimaryButton>
      </form>

      <div style={{
        marginTop: 20, padding: '14px 16px', borderRadius: 14, display: 'flex', alignItems: 'center', gap: 12,
        backgroundColor: user.email_verified_at ? C.primaryAlpha : 'rgba(30,58,95,0.06)',
        border: `1px solid ${user.email_verified_at ? C.primaryBorder : 'rgba(30,58,95,0.14)'}`,
      }}>
        {user.email_verified_at
          ? <CheckCircle2 size={20} color={C.primary} />
          : <Mail size={20} color={C.hint} />}
        <div style={{ flex: 1 }}>
          <p style={{ fontSize: 14, fontWeight: 700, color: C.text, margin: 0 }}>
            {user.email_verified_at ? 'email 已驗證' : 'email 尚未驗證'}
          </p>
          <p style={{ fontSize: 12, color: C.hint, margin: '2px 0 0' }}>
            {user.email_verified_at
              ? '忘記密碼時，重設連結會寄到這個信箱'
              : features?.mail_enabled ? '驗證後，忘記密碼時才能收到重設連結' : '寄信功能尚未設定，暫時無法驗證'}
          </p>
        </div>
        {!user.email_verified_at && features?.mail_enabled && (
          <button type="button" onClick={sendVerification} disabled={sending} style={{
            padding: '7px 14px', borderRadius: 99, cursor: sending ? 'default' : 'pointer',
            backgroundColor: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
            fontSize: 12, fontWeight: 700, color: C.primary, whiteSpace: 'nowrap',
          }}>
            {sending ? '寄送中…' : '寄送驗證信'}
          </button>
        )}
      </div>
    </section>
  );
}

/* ─── 登入密碼 ─────────────────────────────────────────────────── */
function PasswordCard() {
  const { user, refreshUser } = useAuth();
  const router = useRouter();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [now] = useState(Date.now);

  const changedDays = user?.password_changed_at
    ? Math.floor((now - new Date(user.password_changed_at).getTime()) / 86_400_000)
    : null;
  const changedAgo = changedDays === null ? '—' : changedDays <= 0 ? '今天' : `${changedDays} 天前`;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (next.length < 8) return setError('新密碼至少需要 8 個字元');
    if (next !== confirm) return setError('兩次密碼輸入不一致');
    setSaving(true);
    try {
      const res = await authApi.updateSecurity({ current_password: current, new_password: next });
      if (!res.ok) return setError(await readApiError(res, '變更失敗'));
      // 後端會登出所有裝置（包含這一台），請重新登入
      await refreshUser();
      router.push('/login?next=/settings');
    } catch {
      setError('網路錯誤，請稍後再試');
    } finally {
      setSaving(false);
    }
  };

  return (
    <section style={card}>
      <CardTitle Icon={KeyRound} title="登入密碼" desc={`上次變更：${changedAgo}。變更後所有裝置都需要重新登入。`} />
      {error && <Notice>{error}</Notice>}
      <form onSubmit={submit} style={formCol}>
        <PasswordField id="current-password" label="目前密碼" autoComplete="current-password"
          value={current} onChange={(e) => setCurrent(e.target.value)} required />
        <PasswordField id="new-password" label="新密碼（至少 8 碼）" autoComplete="new-password"
          value={next} onChange={(e) => setNext(e.target.value)} required minLength={8} />
        <PasswordField id="confirm-password" label="確認新密碼" autoComplete="new-password"
          value={confirm} onChange={(e) => setConfirm(e.target.value)} required minLength={8} />
        <PrimaryButton loading={saving} loadingText="變更中…" style={smallBtn}>變更密碼</PrimaryButton>
      </form>
    </section>
  );
}

/* ─── 兩步驟驗證 ───────────────────────────────────────────────── */
type SetupData = { secret: string; otpauth_uri: string; qr_svg: string };

function TwoFactorCard() {
  const { user, refreshUser } = useAuth();
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [setup, setSetup] = useState<SetupData | null>(null);
  const [msg, setMsg] = useState<{ kind: 'error' | 'success'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  if (!user) return null;
  const enabled = user.two_factor_enabled;

  const run = async (fn: () => Promise<void>) => {
    setMsg(null);
    setBusy(true);
    try { await fn(); } catch { setMsg({ kind: 'error', text: '網路錯誤，請稍後再試' }); } finally { setBusy(false); }
  };

  const startSetup = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      const res = await authApi.twoFactorSetup(password);
      if (!res.ok) return setMsg({ kind: 'error', text: await readApiError(res, '無法開始設定') });
      setSetup(await res.json());
      setPassword('');
      setCode('');
    });
  };

  const confirmSetup = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      const res = await authApi.twoFactorEnable(code);
      if (!res.ok) { setCode(''); return setMsg({ kind: 'error', text: await readApiError(res, '驗證碼錯誤') }); }
      setSetup(null);
      setCode('');
      await refreshUser();
      setMsg({ kind: 'success', text: '已開啟兩步驟驗證。之後登入時，輸入密碼後還需要輸入 App 上的驗證碼。' });
    });
  };

  const disable = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      const res = await authApi.twoFactorDisable(password, code);
      if (!res.ok) { setCode(''); return setMsg({ kind: 'error', text: await readApiError(res, '無法關閉') }); }
      setPassword('');
      setCode('');
      await refreshUser();
      setMsg({ kind: 'success', text: '已關閉兩步驟驗證。' });
    });
  };

  const copySecret = async () => {
    if (!setup) return;
    try {
      await navigator.clipboard.writeText(setup.secret);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* 部分瀏覽器（非 https）不支援剪貼簿，使用者可手動選取 */ }
  };

  return (
    <section style={card}>
      <CardTitle
        Icon={enabled ? ShieldCheck : ShieldOff}
        title="兩步驟驗證"
        desc={enabled ? '已開啟：登入時需要輸入手機 App 上的驗證碼' : '尚未開啟：建議所有管理員都開啟'}
      />
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}

      {enabled && (
        <form onSubmit={disable} style={formCol}>
          <p style={{ fontSize: 13, color: C.muted, margin: 0, lineHeight: 1.7 }}>
            要關閉兩步驟驗證，請輸入密碼與目前 App 上的驗證碼。手機遺失時，請洽其他管理員在伺服器上協助重設。
          </p>
          <PasswordField id="tfa-disable-password" label="密碼" autoComplete="current-password"
            value={password} onChange={(e) => setPassword(e.target.value)} required />
          <CodeField id="tfa-disable-code" label="驗證碼" value={code} onChange={setCode} />
          <PrimaryButton loading={busy} loadingText="處理中…" disabled={code.length !== 6}
            style={{ ...smallBtn, backgroundColor: C.coral }}>關閉兩步驟驗證</PrimaryButton>
        </form>
      )}

      {!enabled && !setup && (
        <form onSubmit={startSetup} style={formCol}>
          <p style={{ fontSize: 13, color: C.muted, margin: 0, lineHeight: 1.7 }}>
            需要手機上的驗證器 App，例如 Google Authenticator 或 Microsoft Authenticator。先輸入密碼確認是本人。
          </p>
          <PasswordField id="tfa-setup-password" label="密碼" autoComplete="current-password"
            value={password} onChange={(e) => setPassword(e.target.value)} required />
          <PrimaryButton loading={busy} loadingText="產生中…" style={smallBtn}>開始設定</PrimaryButton>
        </form>
      )}

      {!enabled && setup && (
        <form onSubmit={confirmSetup} style={formCol}>
          <ol style={{ fontSize: 13, color: C.muted, margin: 0, paddingLeft: 20, lineHeight: 1.8 }}>
            <li>用驗證器 App 掃描下方 QR code</li>
            <li>輸入 App 上顯示的 6 位數驗證碼，完成開啟</li>
          </ol>
          <div style={{ display: 'flex', justifyContent: 'center' }}>
            {/* eslint-disable-next-line @next/next/no-img-element -- 後端產生的 SVG，不需要 next/image 最佳化 */}
            <img
              src={`data:image/svg+xml;utf8,${encodeURIComponent(setup.qr_svg)}`}
              alt="兩步驟驗證 QR code"
              width={200}
              height={200}
              style={{ backgroundColor: '#fff', borderRadius: 12, padding: 8 }}
            />
          </div>
          <div>
            <p style={{ fontSize: 12, color: C.hint, margin: '0 0 6px' }}>無法掃描時，在 App 選「手動輸入」並填入這組金鑰：</p>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <code style={{
                flex: 1, padding: '10px 12px', borderRadius: 10, backgroundColor: 'rgba(255,255,255,0.7)',
                border: `1px solid ${C.primaryBorder}`, fontSize: 13, letterSpacing: 1, wordBreak: 'break-all', color: C.text,
              }}>{setup.secret}</code>
              <button type="button" onClick={copySecret} aria-label="複製金鑰" style={{
                padding: 10, borderRadius: 10, border: `1px solid ${C.primaryBorder}`, cursor: 'pointer',
                backgroundColor: C.primaryAlpha, color: C.primary, display: 'flex',
              }}>
                {copied ? <CheckCircle2 size={16} /> : <Copy size={16} />}
              </button>
            </div>
          </div>
          <CodeField id="tfa-enable-code" label="驗證碼" value={code} onChange={setCode} autoFocus />
          <PrimaryButton loading={busy} loadingText="驗證中…" disabled={code.length !== 6} style={smallBtn}>確認開啟</PrimaryButton>
          <button type="button" onClick={() => { setSetup(null); setCode(''); setMsg(null); }} style={{
            background: 'none', border: 'none', color: C.hint, fontSize: 13, cursor: 'pointer',
          }}>取消</button>
        </form>
      )}
    </section>
  );
}

/* ═══════════════════════════════════════════════════════════════ */
export default function SettingsPage() {
  const { user, logout } = useAuth();
  const router = useRouter();

  const handleLogout = async () => {
    await logout();
    router.push('/dashboard');
  };

  return (
    <AdminOnly title="帳號設定僅限管理員使用">
      <div style={{ minHeight: '100vh', background: 'var(--app-bg-gradient)', paddingBottom: 100 }}>
        <div style={{ maxWidth: 720, margin: '0 auto', padding: '28px 16px 32px' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 24 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <div style={{
                width: 40, height: 40, borderRadius: 12, backgroundColor: C.primaryAlpha,
                border: `1px solid ${C.primaryBorder}`, display: 'flex', alignItems: 'center', justifyContent: 'center',
              }}>
                <Settings size={18} color={C.primary} strokeWidth={2} />
              </div>
              <div>
                <h1 style={{ fontSize: 20, fontWeight: 800, color: C.text, margin: 0, lineHeight: 1.2 }}>管理員帳號設定</h1>
                <p style={{ fontSize: 12, color: C.hint, margin: '2px 0 0' }}>基本資料、密碼與兩步驟驗證</p>
              </div>
            </div>
            <button onClick={handleLogout} style={{
              display: 'flex', alignItems: 'center', gap: 6, padding: '9px 16px', borderRadius: 99, cursor: 'pointer',
              backgroundColor: 'rgba(196,97,74,0.12)', border: '1.5px solid rgba(196,97,74,0.30)',
              fontSize: 13, fontWeight: 700, color: C.coral, whiteSpace: 'nowrap',
            }}>
              <LogOut size={15} strokeWidth={2} /> 登出
            </button>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            <TwoFactorCard />
            <ProfileCard key={`${user?.username}|${user?.email}`} />
            <PasswordCard />
          </div>
        </div>
      </div>
    </AdminOnly>
  );
}

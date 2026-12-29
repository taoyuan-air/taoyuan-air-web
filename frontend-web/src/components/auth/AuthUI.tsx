'use client';

import React, { useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { C } from '@shared/constants/theme';

/** 登入、忘記密碼、重設密碼、email 驗證等頁面共用的畫面元件 */

export const authCardStyle: React.CSSProperties = {
  width: '100%',
  maxWidth: 440,
  backgroundColor: 'rgba(255,255,255,0.80)',
  border: '1px solid rgba(255,255,255,0.90)',
  borderRadius: 24,
  padding: '40px 36px',
  boxShadow: '0 8px 32px rgba(30,58,95,0.14)',
  boxSizing: 'border-box',
};

export function AuthShell({ title, subtitle, children }: {
  title: string;
  subtitle?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div style={{
      minHeight: '90vh', background: 'var(--app-bg-gradient)',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      padding: '20px 16px',
    }}>
      <div style={authCardStyle}>
        <h1 style={{ fontSize: 24, fontWeight: 800, color: C.text, margin: '0 0 6px' }}>{title}</h1>
        {subtitle && <p style={{ fontSize: 13, color: C.hint, margin: '0 0 28px', lineHeight: 1.6 }}>{subtitle}</p>}
        {children}
      </div>
    </div>
  );
}

export function Notice({ kind = 'error', children }: { kind?: 'error' | 'success' | 'info'; children: React.ReactNode }) {
  const tone = {
    error:   { bg: 'rgba(233,76,120,0.10)', border: 'rgba(233,76,120,0.30)', color: '#E94C78' },
    success: { bg: 'rgba(92,138,118,0.12)', border: 'rgba(92,138,118,0.32)', color: '#3F7A5F' },
    info:    { bg: C.primaryAlpha,          border: C.primaryBorder,          color: C.muted },
  }[kind];
  return (
    <div role={kind === 'error' ? 'alert' : 'status'} style={{
      padding: '12px 16px', borderRadius: 12, marginBottom: 20,
      backgroundColor: tone.bg, border: `1px solid ${tone.border}`,
      fontSize: 13, color: tone.color, lineHeight: 1.6,
    }}>{children}</div>
  );
}

const inputStyle: React.CSSProperties = {
  width: '100%', padding: '11px 14px', borderRadius: 12, boxSizing: 'border-box',
  border: `1px solid ${C.primaryBorder}`, backgroundColor: 'rgba(255,255,255,0.7)',
  fontSize: 14, color: C.text, outline: 'none', fontFamily: 'inherit',
};

export function FieldLabel({ htmlFor, children }: { htmlFor: string; children: React.ReactNode }) {
  return (
    <label htmlFor={htmlFor} style={{ fontSize: 13, fontWeight: 600, color: C.muted, display: 'block', marginBottom: 6 }}>
      {children}
    </label>
  );
}

export function TextField({ id, label, ...props }: { id: string; label: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <input id={id} {...props} style={{ ...inputStyle, ...props.style }} />
    </div>
  );
}

export function PasswordField({ id, label, ...props }: { id: string; label: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  const [show, setShow] = useState(false);
  return (
    <div>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <div style={{ position: 'relative' }}>
        <input id={id} type={show ? 'text' : 'password'} {...props} style={{ ...inputStyle, paddingRight: 44, ...props.style }} />
        <button
          type="button"
          onClick={() => setShow((s) => !s)}
          aria-label={show ? '隱藏密碼' : '顯示密碼'}
          style={{
            position: 'absolute', top: '50%', right: 14, transform: 'translateY(-50%)',
            border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', color: C.muted,
            display: 'flex',
          }}
        >
          {show ? <EyeOff size={18} /> : <Eye size={18} />}
        </button>
      </div>
    </div>
  );
}

/** 6 位數驗證碼輸入框（手機 App 的 TOTP） */
export function CodeField({ id, label, value, onChange, autoFocus }: {
  id: string; label: string; value: string; onChange: (v: string) => void; autoFocus?: boolean;
}) {
  return (
    <div>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value.replace(/\D/g, '').slice(0, 6))}
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9]{6}"
        maxLength={6}
        required
        autoFocus={autoFocus}
        placeholder="000000"
        style={{ ...inputStyle, fontSize: 22, letterSpacing: 8, textAlign: 'center', fontVariantNumeric: 'tabular-nums' }}
      />
    </div>
  );
}

export function PrimaryButton({ loading, loadingText, children, ...props }: {
  loading?: boolean; loadingText?: string;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  const disabled = loading || props.disabled;
  return (
    <button
      type="submit"
      {...props}
      disabled={disabled}
      style={{
        marginTop: 8, padding: '13px 0', borderRadius: 99, cursor: disabled ? 'default' : 'pointer',
        backgroundColor: C.primary, border: 'none', color: '#fff', width: '100%',
        fontSize: 15, fontWeight: 700, transition: 'opacity 0.18s',
        opacity: disabled ? 0.7 : 1, ...props.style,
      }}
    >
      {loading ? (loadingText ?? '處理中…') : children}
    </button>
  );
}

export const linkStyle: React.CSSProperties = { color: C.primary, fontWeight: 700, textDecoration: 'none' };
export const mutedLinkStyle: React.CSSProperties = { color: C.hint, textDecoration: 'none' };

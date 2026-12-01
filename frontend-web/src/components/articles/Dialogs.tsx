'use client';

import { useState, useEffect, useRef } from 'react';
import { C } from './tokens';
import { REPORT_REASON_LABEL } from '@/lib/articles/types';
import type { ReportReason } from '@/lib/articles/types';

// ── 通用 Modal 底層 ────────────────────────────────────────────────────────────

function Modal({
  open, onClose, title, children,
}: {
  open: boolean; onClose: () => void; title: string; children: React.ReactNode;
}) {
  const dialogRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) dialogRef.current?.focus();
  }, [open]);

  if (!open) return null;

  return (
    <div
      style={{
        position: 'fixed', inset: 0, zIndex: 200,
        backgroundColor: 'rgba(15,29,58,0.45)',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: 16,
      }}
      onClick={e => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        style={{
          backgroundColor: '#fff', borderRadius: 20, padding: '28px 32px',
          maxWidth: 480, width: '100%', boxShadow: '0 20px 60px rgba(15,29,58,0.25)',
          display: 'flex', flexDirection: 'column', gap: 20,
          outline: 'none',
        }}
      >
        <h2 style={{ fontSize: 17, fontWeight: 800, color: C.text, margin: 0 }}>{title}</h2>
        {children}
      </div>
    </div>
  );
}

function ActionButtons({
  onCancel, onConfirm, confirmLabel, confirmColor, loading,
}: {
  onCancel: () => void;
  onConfirm: () => void;
  confirmLabel: string;
  confirmColor?: string;
  loading?: boolean;
}) {
  return (
    <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
      <button onClick={onCancel} disabled={loading} style={ghostBtn}>取消</button>
      <button onClick={onConfirm} disabled={loading} style={{
        ...primaryBtn, backgroundColor: confirmColor ?? C.primary,
        opacity: loading ? 0.6 : 1,
      }}>
        {loading ? '處理中…' : confirmLabel}
      </button>
    </div>
  );
}

// ── SubmitDialog ──────────────────────────────────────────────────────────────

export function SubmitDialog({
  open, onClose, onConfirm, loading,
}: {
  open: boolean; onClose: () => void; onConfirm: () => void; loading?: boolean;
}) {
  return (
    <Modal open={open} onClose={onClose} title="送出審核">
      <p style={{ fontSize: 14, color: C.muted, margin: 0, lineHeight: 1.7 }}>
        文章將送交審核員審核，通過後才會公開。<br />
        <strong style={{ color: C.warning }}>送審後 15 分鐘內無法再次送審。</strong>
      </p>
      <ActionButtons
        onCancel={onClose} onConfirm={onConfirm}
        confirmLabel="確認送審" loading={loading}
      />
    </Modal>
  );
}

// ── RejectDialog ──────────────────────────────────────────────────────────────

const QUICK_REASONS = [
  '缺少可查證來源', '含診斷或醫療建議', '內容與主題無關', '疑似抄襲',
];

export function RejectDialog({
  open, onClose, onConfirm, loading,
}: {
  open: boolean; onClose: () => void;
  onConfirm: (reason: string) => void; loading?: boolean;
}) {
  const [reason, setReason] = useState('');
  const tooShort = reason.trim().length < 5;

  return (
    <Modal open={open} onClose={onClose} title="退件">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <p style={{ fontSize: 13, color: C.hint, margin: 0 }}>快速選項：</p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {QUICK_REASONS.map(r => (
            <button key={r} type="button" onClick={() => setReason(r)} style={{
              padding: '4px 12px', borderRadius: 99, fontSize: 12, fontWeight: 600,
              border: `1px solid ${C.primaryBorder}`, background: reason === r ? C.primaryAlpha : 'none',
              color: C.primary, cursor: 'pointer',
            }}>{r}</button>
          ))}
        </div>
        <textarea
          value={reason}
          onChange={e => setReason(e.target.value)}
          placeholder="請輸入退件理由（至少 4 字）"
          rows={3}
          style={{
            width: '100%', padding: '10px 12px', borderRadius: 10,
            border: `1px solid rgba(30,58,95,0.15)`, fontSize: 13,
            lineHeight: 1.6, resize: 'vertical', boxSizing: 'border-box',
          }}
        />
        {tooShort && reason.length > 0 && (
          <span style={{ fontSize: 11, color: 'rgba(239,68,68,0.9)' }}>退件理由至少 4 字</span>
        )}
      </div>
      <ActionButtons
        onCancel={onClose}
        onConfirm={() => { if (!tooShort) onConfirm(reason); }}
        confirmLabel="確認退件"
        confirmColor="rgba(239,68,68,0.9)"
        loading={loading}
      />
    </Modal>
  );
}

// ── RemoveDialog ──────────────────────────────────────────────────────────────

export function RemoveDialog({
  open, onClose, onConfirm, loading,
}: {
  open: boolean; onClose: () => void;
  onConfirm: (reason: string) => void; loading?: boolean;
}) {
  const [reason, setReason] = useState('');
  const tooShort = reason.trim().length < 5;

  return (
    <Modal open={open} onClose={onClose} title="下架文章">
      <p style={{ fontSize: 14, color: C.muted, margin: 0, lineHeight: 1.7 }}>
        下架後讀者將無法閱讀，但作者仍可在「我的文章」看到。
      </p>
      <textarea
        value={reason}
        onChange={e => setReason(e.target.value)}
        placeholder="請輸入下架理由（至少 4 字）"
        rows={3}
        style={{
          width: '100%', padding: '10px 12px', borderRadius: 10,
          border: `1px solid rgba(30,58,95,0.15)`, fontSize: 13,
          lineHeight: 1.6, resize: 'vertical', boxSizing: 'border-box',
        }}
      />
      {tooShort && reason.length > 0 && (
        <span style={{ fontSize: 11, color: 'rgba(239,68,68,0.9)' }}>下架理由至少 4 字</span>
      )}
      <ActionButtons
        onCancel={onClose}
        onConfirm={() => { if (!tooShort) onConfirm(reason); }}
        confirmLabel="確認下架"
        confirmColor="rgba(239,68,68,0.9)"
        loading={loading}
      />
    </Modal>
  );
}

// ── ReportDialog ──────────────────────────────────────────────────────────────

export function ReportDialog({
  open, onClose, onConfirm, loading,
}: {
  open: boolean; onClose: () => void;
  onConfirm: (reason: ReportReason, detail?: string) => void; loading?: boolean;
}) {
  const [reason, setReason] = useState<ReportReason | ''>('');
  const [detail, setDetail] = useState('');

  return (
    <Modal open={open} onClose={onClose} title="檢舉文章">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {(Object.entries(REPORT_REASON_LABEL) as [ReportReason, string][]).map(([key, label]) => (
            <label key={key} style={{
              display: 'flex', alignItems: 'center', gap: 10,
              padding: '8px 12px', borderRadius: 8, cursor: 'pointer',
              backgroundColor: reason === key ? C.primaryAlpha : 'transparent',
              border: `1px solid ${reason === key ? C.primaryBorder : 'transparent'}`,
            }}>
              <input
                type="radio" name="report-reason" value={key}
                checked={reason === key}
                onChange={() => setReason(key)}
                style={{ accentColor: C.primary }}
              />
              <span style={{ fontSize: 13, color: C.text }}>{label}</span>
            </label>
          ))}
        </div>
        <textarea
          value={detail}
          onChange={e => setDetail(e.target.value)}
          placeholder="補充說明（選填，至多 500 字）"
          maxLength={500}
          rows={3}
          style={{
            width: '100%', padding: '10px 12px', borderRadius: 10,
            border: `1px solid rgba(30,58,95,0.15)`, fontSize: 13,
            lineHeight: 1.6, resize: 'vertical', boxSizing: 'border-box',
          }}
        />
      </div>
      <ActionButtons
        onCancel={onClose}
        onConfirm={() => { if (reason) onConfirm(reason as ReportReason, detail || undefined); }}
        confirmLabel="提交檢舉"
        loading={loading}
      />
    </Modal>
  );
}

// ── ConfirmDialog ─────────────────────────────────────────────────────────────

export function ConfirmDialog({
  open, onClose, onConfirm, title, message, confirmLabel, confirmColor, loading,
}: {
  open: boolean; onClose: () => void; onConfirm: () => void;
  title: string; message: string; confirmLabel?: string;
  confirmColor?: string; loading?: boolean;
}) {
  return (
    <Modal open={open} onClose={onClose} title={title}>
      <p style={{ fontSize: 14, color: C.muted, margin: 0, lineHeight: 1.7 }}>{message}</p>
      <ActionButtons
        onCancel={onClose} onConfirm={onConfirm}
        confirmLabel={confirmLabel ?? '確認'}
        confirmColor={confirmColor}
        loading={loading}
      />
    </Modal>
  );
}

// ── 按鈕樣式 ──────────────────────────────────────────────────────────────────

const ghostBtn: React.CSSProperties = {
  padding: '9px 20px', borderRadius: 10,
  border: `1px solid rgba(30,58,95,0.15)`,
  background: 'none', fontSize: 13, fontWeight: 600,
  color: C.muted, cursor: 'pointer',
};

const primaryBtn: React.CSSProperties = {
  padding: '9px 20px', borderRadius: 10, border: 'none',
  color: '#fff', fontSize: 13, fontWeight: 700, cursor: 'pointer',
};

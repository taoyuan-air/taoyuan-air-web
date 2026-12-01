'use client';

import { C } from './tokens';
import type { AuthorFacingStatus } from '@/lib/articles/types';

const STATUS_CONFIG: Record<AuthorFacingStatus, {
  label: string; color: string; bg: string; border: string;
}> = {
  draft:                    { label: '草稿',       color: C.hint,    bg: 'rgba(122,154,192,0.10)', border: 'rgba(122,154,192,0.25)' },
  pending:                  { label: '審核中',     color: C.warning, bg: C.warningAlpha,           border: C.warningBorder },
  rejected:                 { label: '已退件',     color: C.danger,  bg: C.dangerAlpha,            border: C.dangerBorder },
  published:                { label: '已公開',     color: C.success, bg: C.successAlpha,           border: C.successBorder },
  published_with_draft:     { label: '已公開・草稿',   color: C.primary, bg: C.primaryAlpha, border: C.primaryBorder },
  published_with_pending:   { label: '已公開・審核中', color: C.warning, bg: C.warningAlpha, border: C.warningBorder },
  published_with_rejected:  { label: '已公開・退件',   color: C.danger,  bg: C.dangerAlpha,  border: C.dangerBorder },
  removed:                  { label: '已下架',     color: C.muted,   bg: 'rgba(74,96,128,0.10)',   border: 'rgba(74,96,128,0.25)' },
};

export function StatusBadge({ status }: { status: AuthorFacingStatus }) {
  const cfg = STATUS_CONFIG[status] ?? STATUS_CONFIG.draft;
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', padding: '3px 10px',
      borderRadius: 99, fontSize: 11, fontWeight: 700,
      color: cfg.color, backgroundColor: cfg.bg, border: `1px solid ${cfg.border}`,
      whiteSpace: 'nowrap',
    }}>
      {cfg.label}
    </span>
  );
}

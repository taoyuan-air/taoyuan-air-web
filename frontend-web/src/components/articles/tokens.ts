import type { CSSProperties } from 'react';

export const C = {
  primary:       '#4895EC',
  primaryAlpha:  'rgba(72,149,236,0.12)',
  primaryBorder: 'rgba(72,149,236,0.30)',
  glass:         'rgba(255,255,255,0.52)',
  glassBorder:   'rgba(255,255,255,0.72)',
  glassShadow:   '0 4px 16px rgba(30,58,95,0.10)',
  text:          '#0F1D3A',
  muted:         '#4A6080',
  hint:          '#7A9AC0',

  // 狀態色
  success:       '#22C55E',
  successAlpha:  'rgba(34,197,94,0.12)',
  successBorder: 'rgba(34,197,94,0.30)',
  warning:       '#F59E0B',
  warningAlpha:  'rgba(245,158,11,0.12)',
  warningBorder: 'rgba(245,158,11,0.30)',
  danger:        '#EF4444',
  dangerAlpha:   'rgba(239,68,68,0.12)',
  dangerBorder:  'rgba(239,68,68,0.30)',
} as const;

export const card: CSSProperties = {
  backgroundColor: C.glass,
  border: `1px solid ${C.glassBorder}`,
  borderRadius: 20,
  boxShadow: C.glassShadow,
};

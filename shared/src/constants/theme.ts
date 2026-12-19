export const palette = {
  primary: "#4895EC",
  primarySoft: "#DBEAFE",
  primaryMid: "#93C5FD",
  primaryDeep: "#2871CC",
  accentRed: "#E94C78",
  accentYellow: "#d7ae29",
  accentBlue: "#8AB3FF",
  accentGreen: "#79b360",
  bgBase: "#F0F6FF",
  bgCard: "#FFFFFF",
  surface: "#FFFFFF",
  background: "#F0F6FF",
  backgroundSecondary: "#F8F9FA",
  text: "#0F1D3A",
  textMain: "#0F1D3A",
  textSecondary: "#4A6080",
  textMuted: "#9CA3AF",
  borderSoft: "#BFDBFE",
  borderLight: "#E5E7EB",
  shadow: "#1E3A5F",
} as const;

export const semantic = {
  success: palette.accentGreen,
  warning: palette.accentYellow,
  info: palette.accentBlue,
  danger: palette.accentRed,
} as const;

export const Colors = palette;

export const gradients = {
  page: [palette.bgBase, "#E0EEFF"] as [string, string],
  highlight: [palette.primarySoft, "#C7DCFF"] as [string, string],
} as const;

// ─── Design tokens (C) ────────────────────────────────────────────────────────
// 全站共用的 UI token，各頁面直接 import { C } from '@shared/constants/theme'
// glass 系列各頁略有不同透明度
export const C = {
  // 主色
  primary:       '#4895EC',
  primaryAlpha:  'rgba(72,149,236,0.12)',
  primaryBorder: 'rgba(72,149,236,0.30)',
  // 文字
  text:          '#0F1D3A',
  muted:         '#4A6080',
  hint:          '#7A9AC0',
  // 玻璃擬態
  glass:         'rgba(255,255,255,0.52)',
  glassBorder:   'rgba(255,255,255,0.72)',
  glassShadow:   '0 4px 16px rgba(30,58,95,0.10)',
} as const;

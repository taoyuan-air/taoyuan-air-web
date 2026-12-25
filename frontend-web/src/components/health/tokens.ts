import type { CSSProperties } from 'react';
import { C } from '@shared/constants/theme';

/**
 * 健康與防護頁共用設計 token。
 * 顏色定義集中在 shared/src/constants/theme.ts，此處直接 re-export。
 */
export { C };

export const card: CSSProperties = {
  backgroundColor: C.glass,
  border: `1px solid ${C.glassBorder}`,
  borderRadius: 20,
  boxShadow: C.glassShadow,
};

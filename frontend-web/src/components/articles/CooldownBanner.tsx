'use client';

import { Clock } from 'lucide-react';
import { C } from './tokens';
import { formatCountdown } from '@/lib/articles/useCooldown';

export function CooldownBanner({ remaining }: { remaining: number }) {
  if (remaining <= 0) return null;
  return (
    <div style={{
      padding: '10px 16px', borderRadius: 10,
      backgroundColor: C.warningAlpha,
      border: `1px solid ${C.warningBorder}`,
      display: 'flex', alignItems: 'center', gap: 10,
    }}>
      <Clock size={18} color={C.warning} strokeWidth={2} />
      <div>
        <p style={{ fontSize: 13, fontWeight: 700, color: C.warning, margin: 0 }}>
          送審冷卻中
        </p>
        <p style={{ fontSize: 12, color: C.muted, margin: 0 }}>
          距離下次可送審：<strong style={{ fontFamily: 'monospace' }}>{formatCountdown(remaining)}</strong>
        </p>
      </div>
    </div>
  );
}

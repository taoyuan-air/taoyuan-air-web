'use client';

import { BadgeCheck } from 'lucide-react';
import { C } from './tokens';

export function ExpertBadge({ title }: { title: string }) {
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 4,
      padding: '2px 8px', borderRadius: 99,
      backgroundColor: 'rgba(72,149,236,0.10)',
      border: '1px solid rgba(72,149,236,0.25)',
      fontSize: 11, fontWeight: 700, color: C.primary,
      whiteSpace: 'nowrap',
    }}>
      <BadgeCheck size={12} strokeWidth={2.5} />
      {title}
    </span>
  );
}

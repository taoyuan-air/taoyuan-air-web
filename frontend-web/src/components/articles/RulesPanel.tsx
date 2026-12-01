'use client';

import { C } from './tokens';

const RULES = [
  '內容須有可查證的參考來源，並於下方「參考來源」列出。',
  '僅做知識性說明，不得提供診斷、治療、用藥或個人化醫療建議。',
  '不得包含商品廣告、導購或個人聯絡資訊。',
  '引用他人文字請簡短並標明出處；不得貼上整段他人著作。',
  '文章送出後由審核員審核，通過後才會公開。',
];

export function RulesPanel() {
  return (
    <div style={{
      padding: '16px 18px', borderRadius: 14,
      backgroundColor: C.primaryAlpha,
      border: `1px solid ${C.primaryBorder}`,
    }}>
      <p style={{ fontSize: 12, fontWeight: 800, color: C.primary, margin: '0 0 10px', letterSpacing: 0.5 }}>
        撰寫守則
      </p>
      <ol style={{ margin: 0, paddingLeft: 18, display: 'flex', flexDirection: 'column', gap: 8 }}>
        {RULES.map((rule, i) => (
          <li key={i} style={{ fontSize: 12, lineHeight: 1.7, color: C.muted }}>
            {rule}
          </li>
        ))}
      </ol>
    </div>
  );
}

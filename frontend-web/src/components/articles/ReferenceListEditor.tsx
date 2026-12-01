'use client';

import { C } from './tokens';
import type { ArticleReference } from '@/lib/articles/types';

interface Props {
  refs: ArticleReference[];
  onChange: (refs: ArticleReference[]) => void;
  errors?: Record<string, string>;
}

export function ReferenceListEditor({ refs, onChange, errors = {} }: Props) {
  const add = () => {
    if (refs.length >= 10) return;
    onChange([...refs, { title: '', url: '' }]);
  };

  const remove = (i: number) => onChange(refs.filter((_, idx) => idx !== i));

  const update = (i: number, field: keyof ArticleReference, value: string) => {
    const next = refs.map((r, idx) => idx === i ? { ...r, [field]: value } : r);
    onChange(next);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {refs.map((ref, i) => (
        <div key={i} style={{
          display: 'flex', flexDirection: 'column', gap: 6,
          padding: '12px 14px', borderRadius: 10,
          border: `1px solid rgba(30,58,95,0.12)`,
          backgroundColor: 'rgba(255,255,255,0.6)',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 11, fontWeight: 700, color: C.hint }}>來源 {i + 1}</span>
            <button
              type="button"
              onClick={() => remove(i)}
              aria-label={`刪除來源 ${i + 1}`}
              style={{
                marginLeft: 'auto', padding: '2px 8px', borderRadius: 6,
                border: '1px solid rgba(239,68,68,0.3)', background: 'none',
                color: 'rgba(239,68,68,0.8)', fontSize: 11, cursor: 'pointer',
              }}
            >
              移除
            </button>
          </div>
          <input
            type="text"
            value={ref.title}
            onChange={e => update(i, 'title', e.target.value)}
            placeholder="來源標題（1–100 字）"
            maxLength={100}
            style={inputStyle(!!errors[`refs[${i}].title`])}
          />
          {errors[`refs[${i}].title`] && (
            <span style={errStyle}>{errors[`refs[${i}].title`]}</span>
          )}
          <input
            type="url"
            value={ref.url}
            onChange={e => update(i, 'url', e.target.value)}
            placeholder="https://..."
            style={inputStyle(!!errors[`refs[${i}].url`])}
          />
          {errors[`refs[${i}].url`] && (
            <span style={errStyle}>{errors[`refs[${i}].url`]}</span>
          )}
        </div>
      ))}

      {refs.length < 10 && (
        <button
          type="button"
          onClick={add}
          style={{
            padding: '8px 16px', borderRadius: 10,
            border: `1px dashed ${C.primaryBorder}`,
            background: 'none', color: C.primary, fontSize: 13, fontWeight: 600,
            cursor: 'pointer', textAlign: 'center',
          }}
        >
          + 新增來源
        </button>
      )}
      {errors.refs && <span style={errStyle}>{errors.refs}</span>}
    </div>
  );
}

function inputStyle(hasError: boolean): React.CSSProperties {
  return {
    width: '100%', padding: '8px 12px', borderRadius: 8, fontSize: 13,
    border: `1px solid ${hasError ? 'rgba(239,68,68,0.5)' : 'rgba(30,58,95,0.15)'}`,
    backgroundColor: 'rgba(255,255,255,0.8)', color: '#0F1D3A',
    outline: 'none', boxSizing: 'border-box',
  };
}
const errStyle: React.CSSProperties = { fontSize: 11, color: 'rgba(239,68,68,0.9)' };

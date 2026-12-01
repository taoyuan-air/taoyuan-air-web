'use client';

import { useRef } from 'react';
import { EditorToolbar } from './EditorToolbar';
import { SafeMarkdown } from './SafeMarkdown';
import { C } from './tokens';

interface MarkdownEditorProps {
  value: string;
  onChange: (v: string) => void;
  previewMode?: boolean;
  error?: string;
}

export function MarkdownEditor({ value, onChange, previewMode, error }: MarkdownEditorProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const len = value.length;
  const overLimit = len > 10000;
  const tooShort = len < 200;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>
      {!previewMode && (
        <EditorToolbar textareaRef={textareaRef} onChange={onChange} />
      )}
      <div style={{
        border: `1px solid ${error ? 'rgba(239,68,68,0.5)' : 'rgba(30,58,95,0.15)'}`,
        borderRadius: previewMode ? 10 : '0 0 10px 10px',
        overflow: 'hidden',
        minHeight: 320,
      }}>
        {previewMode ? (
          <div style={{ padding: '16px 20px', minHeight: 320 }}>
            {value ? (
              <SafeMarkdown content={value} />
            ) : (
              <p style={{ color: C.hint, fontSize: 14 }}>（尚無內容）</p>
            )}
          </div>
        ) : (
          <textarea
            ref={textareaRef}
            value={value}
            onChange={e => onChange(e.target.value)}
            placeholder="請輸入文章內文（至少 200 字，支援 Markdown 格式，不支援圖片與 HTML）&#10;&#10;## 章節標題&#10;&#10;內文段落..."
            style={{
              width: '100%', minHeight: 320, padding: '16px 20px',
              border: 'none', outline: 'none', resize: 'vertical',
              fontFamily: 'monospace', fontSize: 14, lineHeight: 1.7,
              color: C.text, backgroundColor: 'transparent',
              boxSizing: 'border-box',
            }}
          />
        )}
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4 }}>
        <span style={{ fontSize: 11, color: error ? 'rgba(239,68,68,0.9)' : C.hint }}>
          {error || (tooShort && len > 0 ? `還需要 ${200 - len} 字才達到最低要求` : '')}
        </span>
        <span style={{ fontSize: 11, color: overLimit ? 'rgba(239,68,68,0.9)' : C.hint }}>
          {len.toLocaleString()} / 10,000
        </span>
      </div>
    </div>
  );
}

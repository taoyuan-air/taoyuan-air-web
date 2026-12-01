'use client';

import React from 'react';
import { Bold, Italic, Heading2, Heading3, List, ListOrdered, Quote, Link } from 'lucide-react';
import { C } from './tokens';

type ToolbarAction =
  | 'bold' | 'italic' | 'h2' | 'h3' | 'ul' | 'ol' | 'quote' | 'link';

interface EditorToolbarProps {
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
  onChange: (value: string) => void;
}

function insertAround(
  textarea: HTMLTextAreaElement,
  before: string,
  after: string,
  placeholder: string,
  onChange: (v: string) => void,
) {
  const start = textarea.selectionStart;
  const end = textarea.selectionEnd;
  const selected = textarea.value.slice(start, end) || placeholder;
  const newValue =
    textarea.value.slice(0, start) + before + selected + after + textarea.value.slice(end);
  onChange(newValue);
  setTimeout(() => {
    textarea.focus();
    textarea.setSelectionRange(start + before.length, start + before.length + selected.length);
  }, 0);
}

function insertLinePrefix(
  textarea: HTMLTextAreaElement,
  prefix: string,
  onChange: (v: string) => void,
) {
  const start = textarea.selectionStart;
  const lineStart = textarea.value.lastIndexOf('\n', start - 1) + 1;
  const newValue =
    textarea.value.slice(0, lineStart) + prefix + textarea.value.slice(lineStart);
  onChange(newValue);
  setTimeout(() => {
    textarea.focus();
    textarea.setSelectionRange(start + prefix.length, start + prefix.length);
  }, 0);
}

const TOOLS: { action: ToolbarAction; label: React.ReactNode; title: string }[] = [
  { action: 'bold',   label: <Bold size={14} strokeWidth={2.5} />,        title: '粗體' },
  { action: 'italic', label: <Italic size={14} strokeWidth={2.5} />,      title: '斜體' },
  { action: 'h2',     label: <Heading2 size={14} strokeWidth={2.5} />,    title: '二級標題' },
  { action: 'h3',     label: <Heading3 size={14} strokeWidth={2.5} />,    title: '三級標題' },
  { action: 'ul',     label: <List size={14} strokeWidth={2.5} />,        title: '項目清單' },
  { action: 'ol',     label: <ListOrdered size={14} strokeWidth={2.5} />, title: '編號清單' },
  { action: 'quote',  label: <Quote size={14} strokeWidth={2.5} />,       title: '引用' },
  { action: 'link',   label: <Link size={14} strokeWidth={2.5} />,        title: '連結' },
];

export function EditorToolbar({ textareaRef, onChange }: EditorToolbarProps) {
  const handle = (action: ToolbarAction) => {
    const ta = textareaRef.current;
    if (!ta) return;
    switch (action) {
      case 'bold':  return insertAround(ta, '**', '**', '粗體文字', onChange);
      case 'italic': return insertAround(ta, '*', '*', '斜體文字', onChange);
      case 'h2':    return insertLinePrefix(ta, '## ', onChange);
      case 'h3':    return insertLinePrefix(ta, '### ', onChange);
      case 'ul':    return insertLinePrefix(ta, '- ', onChange);
      case 'ol':    return insertLinePrefix(ta, '1. ', onChange);
      case 'quote': return insertLinePrefix(ta, '> ', onChange);
      case 'link':  return insertAround(ta, '[', '](https://)', '連結文字', onChange);
    }
  };

  return (
    <div style={{
      display: 'flex', gap: 4, flexWrap: 'wrap',
      padding: '6px 10px',
      backgroundColor: 'rgba(30,58,95,0.04)',
      borderBottom: `1px solid rgba(30,58,95,0.10)`,
      borderRadius: '10px 10px 0 0',
    }}>
      {TOOLS.map(tool => (
        <button
          key={tool.action}
          type="button"
          title={tool.title}
          aria-label={tool.title}
          onClick={() => handle(tool.action)}
          style={{
            padding: '6px 10px', borderRadius: 6, border: `1px solid transparent`,
            background: 'none', cursor: 'pointer', fontSize: 13, fontWeight: 700,
            color: C.muted, minWidth: 32,
            display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
            transition: 'all 0.15s',
          }}
          onMouseEnter={e => {
            (e.currentTarget as HTMLButtonElement).style.backgroundColor = C.primaryAlpha;
            (e.currentTarget as HTMLButtonElement).style.borderColor = C.primaryBorder;
            (e.currentTarget as HTMLButtonElement).style.color = C.primary;
          }}
          onMouseLeave={e => {
            (e.currentTarget as HTMLButtonElement).style.backgroundColor = 'transparent';
            (e.currentTarget as HTMLButtonElement).style.borderColor = 'transparent';
            (e.currentTarget as HTMLButtonElement).style.color = C.muted;
          }}
        >
          {tool.label}
        </button>
      ))}
    </div>
  );
}

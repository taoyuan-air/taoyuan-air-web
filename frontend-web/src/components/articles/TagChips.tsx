'use client';

import { C } from './tokens';
import { ARTICLE_TAGS } from '@/lib/articles/types';
import type { ArticleTag } from '@/lib/articles/types';

interface TagChipsProps {
  tags: ArticleTag[];
  selected?: ArticleTag | null;
  onSelect?: (tag: ArticleTag | null) => void;
  showAll?: boolean;
}

export function TagChips({ tags, selected, onSelect, showAll }: TagChipsProps) {
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
      {showAll && (
        <button
          onClick={() => onSelect?.(null)}
          style={chipStyle(!selected)}
        >
          全部
        </button>
      )}
      {tags.map(tag => (
        <button
          key={tag}
          onClick={() => onSelect?.(selected === tag ? null : tag)}
          style={chipStyle(selected === tag)}
        >
          {tag}
        </button>
      ))}
    </div>
  );
}

function chipStyle(active: boolean) {
  return {
    padding: '4px 12px', borderRadius: 99, fontSize: 12, fontWeight: 600,
    border: `1px solid ${active ? C.primaryBorder : 'rgba(30,58,95,0.15)'}`,
    backgroundColor: active ? C.primaryAlpha : 'rgba(30,58,95,0.04)',
    color: active ? C.primary : C.muted,
    cursor: 'pointer', background: active ? C.primaryAlpha : 'rgba(30,58,95,0.04)',
    transition: 'all 0.15s ease',
  } as React.CSSProperties;
}

/** 多選版，用於編輯頁 */
export function TagChipsMulti({
  selected, onChange,
}: {
  selected: ArticleTag[];
  onChange: (tags: ArticleTag[]) => void;
}) {
  const toggle = (tag: ArticleTag) => {
    if (selected.includes(tag)) {
      onChange(selected.filter(t => t !== tag));
    } else if (selected.length < 5) {
      onChange([...selected, tag]);
    }
  };
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
      {ARTICLE_TAGS.map(tag => {
        const active = selected.includes(tag);
        return (
          <button key={tag} onClick={() => toggle(tag)} style={chipStyle(active)}>
            {tag}
          </button>
        );
      })}
    </div>
  );
}

'use client';

import Link from 'next/link';
import { C, card } from './tokens';
import { ExpertBadge } from './ExpertBadge';
import { TagChips } from './TagChips';
import type { PublicArticleListItem } from '@/lib/articles/types';

export function ArticleCard({ article }: { article: PublicArticleListItem }) {
  const date = new Date(article.published_at).toLocaleDateString('zh-TW', {
    year: 'numeric', month: 'long', day: 'numeric',
  });

  return (
    <Link href={`/articles/${article.id}`} style={{ textDecoration: 'none' }}>
      <div style={{
        ...card,
        padding: '20px 24px',
        display: 'flex', flexDirection: 'column', gap: 10,
        transition: 'box-shadow 0.2s, transform 0.2s',
        cursor: 'pointer',
      }}
        onMouseEnter={e => {
          (e.currentTarget as HTMLDivElement).style.boxShadow = '0 8px 32px rgba(30,58,95,0.16)';
          (e.currentTarget as HTMLDivElement).style.transform = 'translateY(-2px)';
        }}
        onMouseLeave={e => {
          (e.currentTarget as HTMLDivElement).style.boxShadow = C.glassShadow;
          (e.currentTarget as HTMLDivElement).style.transform = 'none';
        }}
      >
        <TagChips tags={article.tags} />

        <h3 style={{ fontSize: 17, fontWeight: 800, color: C.text, margin: 0, lineHeight: 1.4 }}>
          {article.title}
        </h3>

        <p style={{ fontSize: 13, color: C.muted, margin: 0, lineHeight: 1.7 }}>
          {article.summary || article.title}
        </p>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: C.hint }}>
            {article.author.username}
          </span>
          {article.author.expert_title && (
            <ExpertBadge title={article.author.expert_title} />
          )}
          <span style={{ fontSize: 11, color: C.hint, marginLeft: 'auto' }}>{date}</span>
        </div>
      </div>
    </Link>
  );
}

/** 骨架卡片（載入中佔位） */
export function ArticleCardSkeleton() {
  return (
    <div style={{
      ...card,
      padding: '20px 24px',
      display: 'flex', flexDirection: 'column', gap: 10,
    }}>
      <div style={{ width: 80, height: 22, borderRadius: 99, backgroundColor: 'rgba(30,58,95,0.08)' }} />
      <div style={{ width: '75%', height: 22, borderRadius: 8, backgroundColor: 'rgba(30,58,95,0.08)' }} />
      <div style={{ width: '100%', height: 14, borderRadius: 6, backgroundColor: 'rgba(30,58,95,0.06)' }} />
      <div style={{ width: '60%', height: 14, borderRadius: 6, backgroundColor: 'rgba(30,58,95,0.06)' }} />
    </div>
  );
}

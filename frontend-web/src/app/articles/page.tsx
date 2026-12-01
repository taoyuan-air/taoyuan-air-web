'use client';

import { useState, useEffect, useCallback } from 'react';
import Link from 'next/link';
import { ChevronLeft, ChevronRight, PenLine } from 'lucide-react';
import { useAuth } from '@/lib/auth-context';
import { articlesApi } from '@/lib/articles';
import { ArticleCard, ArticleCardSkeleton } from '@/components/articles/ArticleCard';
import { TagChips } from '@/components/articles/TagChips';
import { C, card } from '@/components/articles/tokens';
import { ARTICLE_TAGS } from '@/lib/articles/types';
import type { PublicArticleListItem, ArticleTag, Page } from '@/lib/articles/types';

const PAGE_SIZE = 10;

export default function ArticlesPage() {
  const { can } = useAuth();
  const [data, setData] = useState<Page<PublicArticleListItem> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [tag, setTag] = useState<ArticleTag | null>(null);
  const [q, setQ] = useState('');
  const [inputQ, setInputQ] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await articlesApi.listPublished({
        page, pageSize: PAGE_SIZE,
        tag: tag ?? undefined,
        q: q || undefined,
      });
      setData(result);
    } catch {
      setError('載入失敗，請重試');
    } finally {
      setLoading(false);
    }
  }, [page, tag, q]);

  useEffect(() => { load(); }, [load]);

  const handleSearch = () => {
    setQ(inputQ);
    setPage(1);
  };

  const handleTagChange = (t: ArticleTag | null) => {
    setTag(t);
    setPage(1);
  };

  const totalPages = data ? Math.ceil(data.total / PAGE_SIZE) : 0;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* 工具列 */}
      <div style={{
        ...card,
        padding: '16px 20px',
        display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center',
      }}>
        {/* 搜尋 */}
        <div style={{ display: 'flex', gap: 8, flex: '1 1 240px' }}>
          <input
            type="text"
            value={inputQ}
            onChange={e => setInputQ(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSearch()}
            placeholder="搜尋文章標題…"
            style={{
              flex: 1, padding: '8px 14px', borderRadius: 10, fontSize: 13,
              border: `1px solid rgba(30,58,95,0.15)`,
              backgroundColor: 'rgba(255,255,255,0.8)', color: C.text, outline: 'none',
            }}
          />
          <button onClick={handleSearch} style={{
            padding: '8px 16px', borderRadius: 10, border: 'none',
            backgroundColor: C.primary, color: '#fff', fontSize: 13,
            fontWeight: 700, cursor: 'pointer',
          }}>搜尋</button>
        </div>

        {/* 右側按鈕 */}
        <div style={{ display: 'flex', gap: 8, marginLeft: 'auto' }}>
          {can('article:edit_own') && (
            <Link href="/articles/new" style={{
              padding: '8px 18px', borderRadius: 10, textDecoration: 'none',
              backgroundColor: C.primary, color: '#fff',
              fontSize: 13, fontWeight: 700,
              display: 'inline-flex', alignItems: 'center', gap: 6,
            }}>
              <PenLine size={14} strokeWidth={2.5} />
              撰寫文章
            </Link>
          )}
        </div>
      </div>

      {/* 分類 chips */}
      <TagChips
        tags={ARTICLE_TAGS}
        selected={tag}
        onSelect={handleTagChange}
        showAll
      />

      {/* 文章列表 */}
      {loading ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {[1, 2, 3].map(i => <ArticleCardSkeleton key={i} />)}
        </div>
      ) : error ? (
        <div style={{ textAlign: 'center', padding: '40px 0' }}>
          <p style={{ color: C.muted }}>{error}</p>
          <button onClick={load} style={{
            marginTop: 10, padding: '8px 20px', borderRadius: 10,
            border: `1px solid ${C.primaryBorder}`, background: C.primaryAlpha,
            color: C.primary, fontWeight: 700, cursor: 'pointer', fontSize: 13,
          }}>重試</button>
        </div>
      ) : data?.items.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '60px 0', color: C.hint }}>
          <p style={{ fontSize: 15 }}>目前沒有符合條件的文章</p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {data?.items.map(article => (
            <ArticleCard key={article.id} article={article} />
          ))}
        </div>
      )}

      {/* 分頁 */}
      {totalPages > 1 && (
        <div style={{ display: 'flex', justifyContent: 'center', gap: 8, marginTop: 8 }}>
          <button
            onClick={() => setPage(p => Math.max(1, p - 1))}
            disabled={page <= 1}
            style={pageBtn(false)}
          >
            <ChevronLeft size={16} />
          </button>
          {Array.from({ length: totalPages }, (_, i) => i + 1).map(p => (
            <button key={p} onClick={() => setPage(p)} style={pageBtn(p === page)}>
              {p}
            </button>
          ))}
          <button
            onClick={() => setPage(p => Math.min(totalPages, p + 1))}
            disabled={page >= totalPages}
            style={pageBtn(false)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      )}
    </div>
  );
}

function pageBtn(active: boolean): React.CSSProperties {
  return {
    padding: '6px 14px', borderRadius: 8, fontSize: 13, fontWeight: active ? 700 : 500,
    border: `1px solid ${active ? C.primaryBorder : 'rgba(30,58,95,0.15)'}`,
    backgroundColor: active ? C.primaryAlpha : 'transparent',
    color: active ? C.primary : C.muted,
    cursor: 'pointer',
  };
}

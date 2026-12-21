'use client';

import { useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { ArrowLeft, Pencil, CheckCircle, XCircle, Eye, EyeOff, Trash2, Tag } from 'lucide-react';
import { AuthGuard } from '@/components/auth/AuthGuard';
import { useAuth } from '@/lib/auth-context';
import { canEditArticles } from '@/lib/auth-utils';
import { articlesApi, ArticleDetail, ArticleRevision } from '@/lib/api/articles';
import { C } from '@shared/constants/theme';
import { ArticleEditModal } from '@/components/health/ArticleEditModal';

/* ── Markdown renderer (simple, no dependency) ───────────────────────────── */
function SimpleMarkdown({ md }: { md: string }) {
  const lines = md.split('\n');
  const elements: React.ReactNode[] = [];
  let key = 0;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.startsWith('## ')) {
      elements.push(<h2 key={key++} style={{ fontSize: 18, fontWeight: 800, color: C.text, margin: '24px 0 10px' }}>{line.slice(3)}</h2>);
    } else if (line.startsWith('# ')) {
      elements.push(<h1 key={key++} style={{ fontSize: 22, fontWeight: 800, color: C.text, margin: '24px 0 12px' }}>{line.slice(2)}</h1>);
    } else if (line.startsWith('- ')) {
      elements.push(
        <div key={key++} style={{ display: 'flex', gap: 8, alignItems: 'flex-start', margin: '4px 0' }}>
          <span style={{ color: C.primary, flexShrink: 0, marginTop: 2 }}>•</span>
          <span style={{ fontSize: 15, lineHeight: 1.75, color: C.text }}>{renderInline(line.slice(2))}</span>
        </div>
      );
    } else if (line.trim() === '') {
      elements.push(<div key={key++} style={{ height: 10 }} />);
    } else {
      elements.push(<p key={key++} style={{ fontSize: 15, lineHeight: 1.85, color: C.text, margin: '4px 0' }}>{renderInline(line)}</p>);
    }
  }
  return <div>{elements}</div>;
}

function renderInline(text: string): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i} style={{ fontWeight: 700 }}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });
}

/* ── Status badge ────────────────────────────────────────────────────────── */
function StatusBadge({ status }: { status: string }) {
  const map: Record<string, { label: string; color: string; bg: string }> = {
    draft:    { label: '草稿', color: '#d7ae29', bg: 'rgba(215,174,41,0.12)' },
    pending:  { label: '待審', color: '#4895EC', bg: 'rgba(72,149,236,0.12)' },
    rejected: { label: '退件', color: '#E94C78', bg: 'rgba(233,76,120,0.12)' },
    approved: { label: '已發布', color: '#79b360', bg: 'rgba(121,179,96,0.12)' },
  };
  const s = map[status] ?? map.draft;
  return (
    <span style={{
      fontSize: 11, fontWeight: 700, color: s.color, backgroundColor: s.bg,
      border: `1px solid ${s.color}44`, padding: '3px 10px', borderRadius: 99,
    }}>{s.label}</span>
  );
}

/* ═══════════════════════════════════════════════════════════════════════════ */
export default function ArticleDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { user } = useAuth();
  const isEditor = canEditArticles(user);

  const [article, setArticle] = useState<ArticleDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editOpen, setEditOpen] = useState(false);
  const [acting, setActing] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const res = await articlesApi.get(id);
      if (!res.ok) { setError('找不到文章'); return; }
      setArticle(await res.json());
    } catch {
      setError('載入失敗');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, [id]);

  const doAction = async (action: 'publish' | 'unpublish' | 'approve' | 'reject', reason?: string) => {
    if (acting) return;
    setActing(true);
    try {
      const res = await articlesApi.action(id, action, reason);
      if (res.ok) setArticle(await res.json());
    } finally {
      setActing(false);
    }
  };

  const displayRev: ArticleRevision | null =
    article?.public_revision ?? article?.open_revision ?? null;

  const isPublished = article?.published_at != null;
  const hasDraft = article?.open_revision != null;

  return (
    <AuthGuard>
      <div style={{ background: 'var(--app-bg-gradient)', minHeight: '100vh' }}>
        <div style={{ maxWidth: '100%', padding: '32px 24px 80px' }}>

          {/* Back button */}
          <button onClick={() => router.push('/health')} style={{
            display: 'inline-flex', alignItems: 'center', gap: 6,
            fontSize: 13, fontWeight: 700, color: C.primary,
            background: 'none', border: 'none', cursor: 'pointer', padding: 0, marginBottom: 24,
          }}>
            <ArrowLeft size={15} strokeWidth={2.5} /> 返回健康頁
          </button>

          {loading && (
            <div style={{ textAlign: 'center', color: C.hint, padding: '60px 0' }}>載入中…</div>
          )}
          {error && (
            <div style={{ textAlign: 'center', color: '#E94C78', padding: '60px 0' }}>{error}</div>
          )}

          {article && displayRev && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>

              {/* Editor toolbar */}
              {isEditor && (
                <div style={{
                  display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap',
                  padding: '12px 16px', borderRadius: 12,
                  backgroundColor: 'rgba(72,149,236,0.06)',
                  border: `1px solid ${C.primaryBorder}`,
                }}>
                  <span style={{ fontSize: 12, fontWeight: 700, color: C.hint, marginRight: 4 }}>編輯工具列</span>

                  <button onClick={() => setEditOpen(true)} style={editorBtn('#4895EC')}>
                    <Pencil size={13} /> 編輯內容
                  </button>

                  {hasDraft && !isPublished && (
                    <button onClick={() => doAction('publish')} disabled={acting} style={editorBtn('#79b360')}>
                      <CheckCircle size={13} /> 發布
                    </button>
                  )}
                  {hasDraft && isPublished && (
                    <button onClick={() => doAction('approve')} disabled={acting} style={editorBtn('#79b360')}>
                      <CheckCircle size={13} /> 套用修訂
                    </button>
                  )}
                  {isPublished && (
                    <button onClick={() => doAction('unpublish')} disabled={acting} style={editorBtn('#E94C78')}>
                      <EyeOff size={13} /> 取消發布
                    </button>
                  )}

                  <div style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
                    {article.open_revision && <StatusBadge status={article.open_revision.status} />}
                    {isPublished && !hasDraft && <StatusBadge status="approved" />}
                  </div>
                </div>
              )}

              {/* Article header */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {/* Tags */}
                <div style={{ display: 'flex', gap: 7, flexWrap: 'wrap' }}>
                  {displayRev.tags.map((tag) => (
                    <span key={tag} style={{
                      display: 'inline-flex', alignItems: 'center', gap: 4,
                      fontSize: 12, fontWeight: 700, color: C.primary,
                      backgroundColor: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
                      padding: '3px 10px', borderRadius: 99,
                    }}>
                      <Tag size={10} strokeWidth={2.5} /> {tag}
                    </span>
                  ))}
                </div>

                {/* Title */}
                <h1 style={{ fontSize: 26, fontWeight: 800, color: C.text, margin: 0, lineHeight: 1.4 }}>
                  {displayRev.title}
                </h1>

                {/* Meta */}
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  {article.author && (
                    <span style={{ fontSize: 13, color: C.muted, fontWeight: 600 }}>
                      {article.author.username}
                      {article.author.expert_title && (
                        <span style={{ fontSize: 11, color: C.hint, fontWeight: 500, marginLeft: 6 }}>
                          [{article.author.expert_title}]
                        </span>
                      )}
                    </span>
                  )}
                  {article.published_at && (
                    <span style={{ fontSize: 12, color: C.hint }}>
                      發布於 {new Date(article.published_at).toLocaleDateString('zh-TW')}
                    </span>
                  )}
                  {!article.published_at && (
                    <span style={{ fontSize: 12, color: '#d7ae29', fontWeight: 600 }}>（尚未發布）</span>
                  )}
                </div>

                {/* Summary */}
                {displayRev.summary && (
                  <p style={{
                    fontSize: 15, lineHeight: 1.75, color: C.muted,
                    borderLeft: `3px solid ${C.primaryBorder}`, paddingLeft: 14, margin: 0,
                  }}>
                    {displayRev.summary}
                  </p>
                )}
              </div>

              {/* Divider */}
              <div style={{ height: 1, backgroundColor: 'rgba(30,58,95,0.08)' }} />

              {/* Body */}
              <div style={{
                backgroundColor: 'rgba(255,255,255,0.65)',
                border: `1px solid ${C.glassBorder}`,
                borderRadius: 16, padding: '28px 24px',
                boxShadow: C.glassShadow,
              }}>
                <SimpleMarkdown md={displayRev.body_md || '（尚無內文）'} />
              </div>

            </div>
          )}
        </div>
      </div>

      {editOpen && article && (
        <ArticleEditModal
          article={article}
          onSave={async (updated) => { setArticle(updated); setEditOpen(false); }}
          onClose={() => setEditOpen(false)}
        />
      )}
    </AuthGuard>
  );
}

function editorBtn(color: string): React.CSSProperties {
  return {
    display: 'inline-flex', alignItems: 'center', gap: 5,
    fontSize: 12, fontWeight: 700, color,
    backgroundColor: `${color}18`,
    border: `1px solid ${color}44`,
    borderRadius: 8, padding: '6px 12px', cursor: 'pointer',
  };
}

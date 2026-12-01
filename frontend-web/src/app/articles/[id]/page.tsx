'use client';

import { useState, useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { ArrowLeft, Flag, ShieldOff } from 'lucide-react';
import { useAuth } from '@/lib/auth-context';
import { articlesApi, ArticlesApiError } from '@/lib/articles';
import { SafeMarkdown } from '@/components/articles/SafeMarkdown';
import { ExpertBadge } from '@/components/articles/ExpertBadge';
import { TagChips } from '@/components/articles/TagChips';
import { ReportDialog, RemoveDialog } from '@/components/articles/Dialogs';
import { C, card } from '@/components/articles/tokens';
import type { PublicArticle } from '@/lib/articles/types';

const ARTICLE_DISCLAIMER =
  '本文為使用者撰寫之知識性內容，經審核後公開，不構成醫療建議。如有健康疑慮請洽醫療專業人員。';

export default function ArticleDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { user, can } = useAuth();

  const [article, setArticle] = useState<PublicArticle | null>(null);
  const [loading, setLoading] = useState(true);
  const [reportOpen, setReportOpen] = useState(false);
  const [removeOpen, setRemoveOpen] = useState(false);
  const [reportLoading, setReportLoading] = useState(false);
  const [removeLoading, setRemoveLoading] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [alreadyReported, setAlreadyReported] = useState(false);

  useEffect(() => {
    articlesApi.getPublished(id)
      .then(setArticle)
      .catch(() => router.replace('/articles'))
      .finally(() => setLoading(false));
  }, [id, router]);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3000);
  };

  const handleReport = async (reason: string, detail?: string) => {
    setReportLoading(true);
    try {
      await articlesApi.report(id, { reason: reason as never, detail });
      setReportOpen(false);
      setAlreadyReported(true);
      showToast('已收到檢舉，審核員將進行處理');
    } catch (e) {
      if (e instanceof ArticlesApiError && e.code === 'ALREADY_REPORTED') {
        setAlreadyReported(true);
        setReportOpen(false);
        showToast('您已檢舉過此文章');
      } else {
        showToast('提交失敗，請稍後再試');
      }
    } finally {
      setReportLoading(false);
    }
  };

  const handleRemove = async (reason: string) => {
    setRemoveLoading(true);
    try {
      await articlesApi.removeArticle(id, reason);
      setRemoveOpen(false);
      showToast('文章已下架');
      setTimeout(() => router.replace('/articles'), 1500);
    } catch {
      showToast('操作失敗，請稍後再試');
    } finally {
      setRemoveLoading(false);
    }
  };

  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: '60px 0', color: C.hint }}>
        載入中…
      </div>
    );
  }

  if (!article) return null;

  const isOwn = user?.id === article.author.id;
  const publishedDate = new Date(article.published_at).toLocaleDateString('zh-TW', {
    year: 'numeric', month: 'long', day: 'numeric',
  });

  return (
    <>
      {/* Toast */}
      {toast && (
        <div style={{
          position: 'fixed', bottom: 24, left: '50%', transform: 'translateX(-50%)',
          backgroundColor: '#0F1D3A', color: '#fff', padding: '12px 24px',
          borderRadius: 12, fontSize: 14, fontWeight: 600, zIndex: 300,
          boxShadow: '0 8px 32px rgba(15,29,58,0.25)',
        }}>
          {toast}
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        {/* 文章卡片 */}
        <div style={{ ...card, padding: '32px 36px', display: 'flex', flexDirection: 'column', gap: 20 }}>
          {/* 分類 */}
          <TagChips tags={article.tags} />

          {/* 標題 */}
          <h1 style={{ fontSize: 26, fontWeight: 900, color: C.text, margin: 0, lineHeight: 1.4 }}>
            {article.title}
          </h1>

          {/* 作者 & 日期 */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 14, fontWeight: 700, color: C.muted }}>
              {article.author.username}
            </span>
            {article.author.expert_title && (
              <ExpertBadge title={article.author.expert_title} />
            )}
            <span style={{ fontSize: 13, color: C.hint, marginLeft: 'auto' }}>
              發佈於 {publishedDate}
            </span>
          </div>

          <div style={{ height: 1, backgroundColor: 'rgba(30,58,95,0.08)' }} />

          {/* 內文 */}
          <SafeMarkdown content={article.body_md} />

          {/* 免責聲明 */}
          <div style={{
            padding: '12px 16px', borderRadius: 10,
            backgroundColor: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
          }}>
            <p style={{ fontSize: 12, color: C.muted, margin: 0, lineHeight: 1.7 }}>
              {ARTICLE_DISCLAIMER}
            </p>
          </div>

          {/* 參考來源 */}
          {article.refs && article.refs.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <p style={{ fontSize: 13, fontWeight: 700, color: C.hint, margin: 0 }}>參考來源</p>
              <ol style={{ margin: 0, paddingLeft: 20, display: 'flex', flexDirection: 'column', gap: 4 }}>
                {article.refs.map((ref: { title: string; url: string }, i: number) => (
                  <li key={i} style={{ fontSize: 13 }}>
                    <a href={ref.url} target="_blank" rel="noopener noreferrer nofollow"
                      style={{ color: C.primary }}>
                      {ref.title}
                    </a>
                  </li>
                ))}
              </ol>
            </div>
          )}

          {/* 操作按鈕 */}
          <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', flexWrap: 'wrap' }}>
            <Link href="/articles" style={{
              padding: '8px 16px', borderRadius: 10,
              border: `1px solid rgba(30,58,95,0.15)`, textDecoration: 'none',
              color: C.muted, fontSize: 13, fontWeight: 600,
              display: 'inline-flex', alignItems: 'center', gap: 6,
            }}>
              <ArrowLeft size={14} strokeWidth={2.5} />
              返回列表
            </Link>

            {!isOwn && can('report:create') && (
              alreadyReported ? (
                <span style={{ padding: '8px 16px', fontSize: 13, color: C.hint }}>
                  您已檢舉過此文章
                </span>
              ) : (
                <button onClick={() => setReportOpen(true)} style={{
                  padding: '8px 16px', borderRadius: 10,
                  border: `1px solid rgba(239,68,68,0.3)`,
                  background: 'none', color: 'rgba(239,68,68,0.8)',
                  fontSize: 13, fontWeight: 600, cursor: 'pointer',
                  display: 'inline-flex', alignItems: 'center', gap: 6,
                }}>
                  <Flag size={14} strokeWidth={2.5} />
                  檢舉
                </button>
              )
            )}

            {can('article:remove') && (
              <button onClick={() => setRemoveOpen(true)} style={{
                padding: '8px 16px', borderRadius: 10,
                border: `1px solid rgba(239,68,68,0.5)`,
                backgroundColor: 'rgba(239,68,68,0.08)',
                color: 'rgba(239,68,68,0.9)',
                fontSize: 13, fontWeight: 700, cursor: 'pointer',
                display: 'inline-flex', alignItems: 'center', gap: 6,
              }}>
                <ShieldOff size={14} strokeWidth={2.5} />
                下架
              </button>
            )}
          </div>
        </div>
      </div>

      <ReportDialog
        open={reportOpen}
        onClose={() => setReportOpen(false)}
        onConfirm={handleReport}
        loading={reportLoading}
      />
      <RemoveDialog
        open={removeOpen}
        onClose={() => setRemoveOpen(false)}
        onConfirm={handleRemove}
        loading={removeLoading}
      />
    </>
  );
}

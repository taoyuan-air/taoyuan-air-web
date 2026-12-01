'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { PenLine } from 'lucide-react';
import { useAuth } from '@/lib/auth-context';
import { articlesApi, ArticlesApiError } from '@/lib/articles';
import { StatusBadge } from '@/components/articles/StatusBadge';
import { ConfirmDialog } from '@/components/articles/Dialogs';
import { C, card } from '@/components/articles/tokens';
import { getAuthorFacingStatus } from '@/lib/articles/types';
import type { Article } from '@/lib/articles/types';

export default function MyArticlesPage() {
  const { can } = useAuth();
  const [articles, setArticles] = useState<Article[]>([]);
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Article | null>(null);
  const [actionLoading, setActionLoading] = useState<string | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3000);
  };

  const load = () => {
    setLoading(true);
    articlesApi.listMine()
      .then(setArticles)
      .catch(() => showToast('載入失敗'))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleWithdraw = async (article: Article) => {
    setActionLoading(article.id);
    try {
      await articlesApi.withdraw(article.id);
      showToast('已撤回');
      load();
    } catch {
      showToast('操作失敗');
    } finally {
      setActionLoading(null);
    }
  };

  const handleDelete = async (article: Article) => {
    setDeleteTarget(null);
    setActionLoading(article.id);
    try {
      await articlesApi.deleteArticle(article.id);
      showToast(article.public_content ? '文章已下架' : '草稿已刪除');
      load();
    } catch {
      showToast('操作失敗');
    } finally {
      setActionLoading(null);
    }
  };

  if (!can('article:edit_own')) {
    return <p style={{ color: C.hint }}>您沒有管理文章的權限</p>;
  }

  return (
    <>
      {toast && (
        <div style={{
          position: 'fixed', bottom: 24, left: '50%', transform: 'translateX(-50%)',
          backgroundColor: '#0F1D3A', color: '#fff', padding: '12px 24px',
          borderRadius: 12, fontSize: 14, fontWeight: 600, zIndex: 300,
        }}>
          {toast}
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ fontSize: 18, fontWeight: 800, color: C.text, margin: 0 }}>我的文章</h2>
        <Link href="/articles/new" style={{
          padding: '8px 18px', borderRadius: 10, textDecoration: 'none',
          backgroundColor: C.primary, color: '#fff', fontSize: 13, fontWeight: 700,
          display: 'inline-flex', alignItems: 'center', gap: 6,
        }}>
          <PenLine size={14} strokeWidth={2.5} />
          撰寫新文章
        </Link>
      </div>

      {loading ? (
        <p style={{ color: C.hint }}>載入中…</p>
      ) : articles.length === 0 ? (
        <div style={{ ...card, padding: '40px', textAlign: 'center' }}>
          <p style={{ color: C.hint, fontSize: 15 }}>還沒有文章，開始撰寫第一篇吧！</p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {articles.map(article => {
            const status = getAuthorFacingStatus(article);
            const isLoading = actionLoading === article.id;
            const title = article.open_revision?.title || article.public_content?.title || '（無標題）';

            return (
              <div key={article.id} style={{
                ...card, padding: '20px 24px',
                display: 'flex', flexDirection: 'column', gap: 10,
              }}>
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
                  <div style={{ flex: 1 }}>
                    <p style={{ fontSize: 16, fontWeight: 800, color: C.text, margin: '0 0 4px' }}>
                      {title}
                    </p>
                    <p style={{ fontSize: 12, color: C.hint, margin: 0 }}>
                      建立於 {new Date(article.created_at).toLocaleDateString('zh-TW')}
                    </p>
                  </div>
                  <StatusBadge status={status} />
                </div>

                {/* 退件理由 */}
                {article.open_revision?.reject_reason && (
                  <div style={{
                    padding: '10px 14px', borderRadius: 8,
                    backgroundColor: 'rgba(239,68,68,0.06)',
                    border: '1px solid rgba(239,68,68,0.20)',
                  }}>
                    <p style={{ fontSize: 12, fontWeight: 700, color: 'rgba(239,68,68,0.9)', margin: '0 0 4px' }}>
                      退件理由
                    </p>
                    <p style={{ fontSize: 13, color: C.muted, margin: 0 }}>
                      {article.open_revision.reject_reason}
                    </p>
                  </div>
                )}

                {/* 下架理由 */}
                {article.removed && (
                  <div style={{
                    padding: '10px 14px', borderRadius: 8,
                    backgroundColor: 'rgba(74,96,128,0.06)',
                    border: '1px solid rgba(74,96,128,0.15)',
                  }}>
                    <p style={{ fontSize: 12, fontWeight: 700, color: C.muted, margin: '0 0 4px' }}>
                      下架原因
                    </p>
                    <p style={{ fontSize: 13, color: C.muted, margin: 0 }}>
                      {article.removed.reason}
                    </p>
                  </div>
                )}

                {/* 操作按鈕 */}
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  {article.public_content && (
                    <Link href={`/articles/${article.id}`} style={outlineBtn}>
                      檢視公開版
                    </Link>
                  )}
                  {(status === 'draft' || status === 'rejected' ||
                    status === 'published_with_draft' || status === 'published_with_rejected' ||
                    status === 'published') && !article.removed && (
                    <Link href={`/articles/${article.id}/edit`} style={outlineBtn}>
                      編輯
                    </Link>
                  )}
                  {(status === 'pending' || status === 'published_with_pending') && (
                    <button
                      onClick={() => handleWithdraw(article)}
                      disabled={isLoading}
                      style={{ ...outlineBtn, border: `1px solid ${C.warningBorder}`, color: C.warning } as React.CSSProperties}
                    >
                      {isLoading ? '處理中…' : '撤回'}
                    </button>
                  )}
                  {!article.removed && (
                    <button
                      onClick={() => setDeleteTarget(article)}
                      disabled={isLoading}
                      style={{ ...outlineBtn, border: '1px solid rgba(239,68,68,0.3)', color: 'rgba(239,68,68,0.8)' } as React.CSSProperties}
                    >
                      {article.public_content ? '下架' : '刪除'}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && handleDelete(deleteTarget)}
        title={deleteTarget?.public_content ? '下架文章' : '刪除草稿'}
        message={
          deleteTarget?.public_content
            ? '下架後讀者將無法閱讀，您仍可在此頁看到原因。確定下架？'
            : '草稿將永久刪除，無法復原。確定刪除？'
        }
        confirmLabel={deleteTarget?.public_content ? '確認下架' : '確認刪除'}
        confirmColor="rgba(239,68,68,0.9)"
      />
    </>
  );
}

const outlineBtn: React.CSSProperties = {
  padding: '6px 14px', borderRadius: 8, fontSize: 12, fontWeight: 600,
  border: `1px solid rgba(30,58,95,0.15)`, textDecoration: 'none',
  color: C.muted, cursor: 'pointer', background: 'none',
  display: 'inline-flex', alignItems: 'center',
};

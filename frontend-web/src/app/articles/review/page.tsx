'use client';

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth } from '@/lib/auth-context';
import { CheckCircle2 } from 'lucide-react';
import { articlesApi } from '@/lib/articles';
import { SafeMarkdown } from '@/components/articles/SafeMarkdown';
import { RejectDialog, ConfirmDialog, RemoveDialog } from '@/components/articles/Dialogs';
import { C, card } from '@/components/articles/tokens';
import { REPORT_REASON_LABEL } from '@/lib/articles/types';
import type { ReviewQueueItem, ReportQueueItem } from '@/lib/articles/types';

export default function ReviewPage() {
  const { user, can } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState<'revisions' | 'reports'>('revisions');
  const [revisions, setRevisions] = useState<ReviewQueueItem[]>([]);
  const [reports, setReports] = useState<ReportQueueItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<string | null>(null);
  const [rejectTarget, setRejectTarget] = useState<string | null>(null);
  const [approveTarget, setApproveTarget] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [expandedRev, setExpandedRev] = useState<string | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3000);
  };

  useEffect(() => {
    if (!can('article:review') && !can('report:handle')) {
      router.replace('/articles');
    }
  }, [can, router]);

  const loadRevisions = async () => {
    try {
      const data = await articlesApi.listPendingRevisions();
      setRevisions(data);
    } catch { /* ignore */ }
  };

  const loadReports = async () => {
    try {
      const data = await articlesApi.listReports({ status: 'open' });
      setReports(data);
    } catch { /* ignore */ }
  };

  const loadAll = async () => {
    setLoading(true);
    await Promise.all([loadRevisions(), loadReports()]);
    setLoading(false);
  };

  useEffect(() => { loadAll(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleApprove = async (revisionId: string) => {
    setApproveTarget(null);
    setActionLoading(revisionId);
    try {
      await articlesApi.approve(revisionId);
      showToast('已通過審核');
      loadRevisions();
    } catch (e: unknown) {
      const msg = (e instanceof Error) ? e.message : '操作失敗';
      showToast(msg);
    } finally {
      setActionLoading(null);
    }
  };

  const handleReject = async (revisionId: string, reason: string) => {
    setRejectTarget(null);
    setActionLoading(revisionId);
    try {
      await articlesApi.reject(revisionId, reason);
      showToast('已退件');
      loadRevisions();
    } catch {
      showToast('操作失敗');
    } finally {
      setActionLoading(null);
    }
  };

  const handleDismissReport = async (reportId: string) => {
    setActionLoading(reportId);
    try {
      await articlesApi.dismissReport(reportId);
      showToast('已駁回檢舉');
      loadReports();
    } catch {
      showToast('操作失敗');
    } finally {
      setActionLoading(null);
    }
  };

  const handleResolveReport = async (reportId: string, removeArticle: boolean) => {
    setActionLoading(reportId);
    try {
      await articlesApi.resolveReport(reportId, undefined, removeArticle);
      showToast(removeArticle ? '已下架文章' : '已處理檢舉');
      loadReports();
    } catch {
      showToast('操作失敗');
    } finally {
      setActionLoading(null);
    }
  };

  if (!can('article:review') && !can('report:handle')) return null;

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

      <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <h2 style={{ fontSize: 18, fontWeight: 800, color: C.text, margin: 0 }}>審核中心</h2>
          <div style={{ display: 'flex', gap: 8 }}>
            {can('article:review') && (
              <button onClick={() => setTab('revisions')} style={tabBtn(tab === 'revisions')}>
                待審文章 {revisions.length > 0 && (
                  <span style={{
                    marginLeft: 6, padding: '1px 7px', borderRadius: 99,
                    backgroundColor: C.primary, color: '#fff', fontSize: 11, fontWeight: 700,
                  }}>{revisions.length}</span>
                )}
              </button>
            )}
            {can('report:handle') && (
              <button onClick={() => setTab('reports')} style={tabBtn(tab === 'reports')}>
                檢舉 {reports.length > 0 && (
                  <span style={{
                    marginLeft: 6, padding: '1px 7px', borderRadius: 99,
                    backgroundColor: 'rgba(239,68,68,0.9)', color: '#fff', fontSize: 11, fontWeight: 700,
                  }}>{reports.length}</span>
                )}
              </button>
            )}
          </div>
        </div>

        {loading ? (
          <p style={{ color: C.hint }}>載入中…</p>
        ) : tab === 'revisions' ? (
          /* 待審文章 */
          revisions.length === 0 ? (
            <div style={{ ...card, padding: '40px', textAlign: 'center' }}>
              <CheckCircle2 size={32} color={C.success} strokeWidth={1.5} style={{ margin: '0 auto 12px', display: 'block' }} />
              <p style={{ color: C.hint }}>目前沒有待審文章</p>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              {revisions.map(item => {
                const isSelf = item.article.author.id === user?.id;
                const isLoading = actionLoading === item.revision.id;
                const expanded = expandedRev === item.revision.id;

                return (
                  <div key={item.revision.id} style={{ ...card, padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 14 }}>
                    {/* 標頭 */}
                    <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
                      <div style={{ flex: 1 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <span style={{ fontSize: 16, fontWeight: 800, color: C.text }}>
                            {item.revision.title}
                          </span>
                          {item.is_update && (
                            <span style={{
                              padding: '2px 8px', borderRadius: 99, fontSize: 11, fontWeight: 700,
                              backgroundColor: C.primaryAlpha, border: `1px solid ${C.primaryBorder}`,
                              color: C.primary,
                            }}>修訂版</span>
                          )}
                        </div>
                        <p style={{ fontSize: 12, color: C.hint, margin: '4px 0 0' }}>
                          作者：{item.article.author.username}　送審：{item.revision.submitted_at ? new Date(item.revision.submitted_at).toLocaleString('zh-TW') : '—'}
                        </p>
                      </div>
                      <button
                        onClick={() => setExpandedRev(expanded ? null : item.revision.id)}
                        style={{
                          padding: '6px 14px', borderRadius: 8, fontSize: 12, fontWeight: 600,
                          border: `1px solid ${C.primaryBorder}`, background: C.primaryAlpha,
                          color: C.primary, cursor: 'pointer',
                        }}
                      >
                        {expanded ? '收合' : '展開內容'}
                      </button>
                    </div>

                    {/* 展開內容 */}
                    {expanded && (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                        {item.is_update && item.article.public_content && (
                          <div style={{
                            display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16,
                          }}>
                            <div>
                              <p style={{ fontSize: 11, fontWeight: 700, color: C.hint, margin: '0 0 8px' }}>目前公開版</p>
                              <div style={{
                                padding: '12px 16px', borderRadius: 10,
                                border: `1px solid rgba(30,58,95,0.12)`,
                                backgroundColor: 'rgba(255,255,255,0.6)',
                                maxHeight: 300, overflowY: 'auto',
                              }}>
                                <SafeMarkdown content={item.article.public_content.body_md} />
                              </div>
                            </div>
                            <div>
                              <p style={{ fontSize: 11, fontWeight: 700, color: C.primary, margin: '0 0 8px' }}>待審版</p>
                              <div style={{
                                padding: '12px 16px', borderRadius: 10,
                                border: `1px solid ${C.primaryBorder}`,
                                backgroundColor: C.primaryAlpha,
                                maxHeight: 300, overflowY: 'auto',
                              }}>
                                <SafeMarkdown content={item.revision.body_md} />
                              </div>
                            </div>
                          </div>
                        )}
                        {!item.is_update && (
                          <div style={{
                            padding: '16px 20px', borderRadius: 10,
                            border: `1px solid rgba(30,58,95,0.12)`,
                            backgroundColor: 'rgba(255,255,255,0.6)',
                            maxHeight: 400, overflowY: 'auto',
                          }}>
                            <SafeMarkdown content={item.revision.body_md} />
                          </div>
                        )}
                        {/* 參考來源 */}
                        {item.revision.refs?.length > 0 && (
                          <div>
                            <p style={{ fontSize: 11, fontWeight: 700, color: C.hint, margin: '0 0 6px' }}>參考來源</p>
                            <ol style={{ margin: 0, paddingLeft: 20 }}>
                              {item.revision.refs.map((ref: { title: string; url: string }, i: number) => (
                                <li key={i} style={{ fontSize: 12 }}>
                                  <a href={ref.url} target="_blank" rel="noopener noreferrer nofollow" style={{ color: C.primary }}>
                                    {ref.title}
                                  </a>
                                </li>
                              ))}
                            </ol>
                          </div>
                        )}
                      </div>
                    )}

                    {/* 操作 */}
                    {isSelf ? (
                      <p style={{ fontSize: 12, color: C.hint, fontStyle: 'italic' }}>不可審核自己的文章</p>
                    ) : (
                      <div style={{ display: 'flex', gap: 10 }}>
                        <button
                          onClick={() => setApproveTarget(item.revision.id)}
                          disabled={isLoading}
                          style={{
                            padding: '8px 20px', borderRadius: 10, border: 'none',
                            backgroundColor: C.success, color: '#fff',
                            fontSize: 13, fontWeight: 700, cursor: 'pointer',
                          }}
                        >
                          通過
                        </button>
                        <button
                          onClick={() => setRejectTarget(item.revision.id)}
                          disabled={isLoading}
                          style={{
                            padding: '8px 20px', borderRadius: 10,
                            border: '1px solid rgba(239,68,68,0.4)',
                            backgroundColor: 'rgba(239,68,68,0.06)',
                            color: 'rgba(239,68,68,0.9)',
                            fontSize: 13, fontWeight: 700, cursor: 'pointer',
                          }}
                        >
                          退件
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )
        ) : (
          /* 檢舉 */
          reports.length === 0 ? (
            <div style={{ ...card, padding: '40px', textAlign: 'center' }}>
              <CheckCircle2 size={32} color={C.success} strokeWidth={1.5} style={{ margin: '0 auto 12px', display: 'block' }} />
              <p style={{ color: C.hint }}>目前沒有待處理檢舉</p>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              {reports.map(item => {
                const isLoading = actionLoading === item.report.id;
                const articleTitle = 'title' in item.article ? item.article.title : '（文章已刪除）';
                return (
                  <div key={item.report.id} style={{ ...card, padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 12 }}>
                    <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
                      <div style={{ flex: 1 }}>
                        <p style={{ fontSize: 15, fontWeight: 800, color: C.text, margin: '0 0 4px' }}>
                          {articleTitle}
                        </p>
                        <p style={{ fontSize: 12, color: C.hint, margin: 0 }}>
                          共 {item.report_count_for_article} 筆檢舉　·　
                          {REPORT_REASON_LABEL[item.report.reason]}
                          {item.report.detail && `：${item.report.detail}`}
                        </p>
                        <p style={{ fontSize: 11, color: C.hint, margin: '4px 0 0' }}>
                          {new Date(item.report.created_at).toLocaleString('zh-TW')}
                        </p>
                      </div>
                    </div>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                      <button onClick={() => handleDismissReport(item.report.id)} disabled={isLoading}
                        style={ghostAction}>駁回</button>
                      <button onClick={() => handleResolveReport(item.report.id, false)} disabled={isLoading}
                        style={ghostAction}>成立但保留</button>
                      <button onClick={() => handleResolveReport(item.report.id, true)} disabled={isLoading}
                        style={{ ...ghostAction, borderColor: 'rgba(239,68,68,0.4)', color: 'rgba(239,68,68,0.9)' } as React.CSSProperties}>
                        成立並下架
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )
        )}
      </div>

      <ConfirmDialog
        open={!!approveTarget}
        onClose={() => setApproveTarget(null)}
        onConfirm={() => approveTarget && handleApprove(approveTarget)}
        title="通過審核"
        message="確定通過此文章審核？通過後將立即公開。"
        confirmLabel="確認通過"
      />
      <RejectDialog
        open={!!rejectTarget}
        onClose={() => setRejectTarget(null)}
        onConfirm={reason => rejectTarget && handleReject(rejectTarget, reason)}
      />
    </>
  );
}

function tabBtn(active: boolean): React.CSSProperties {
  return {
    padding: '8px 18px', borderRadius: 999, fontSize: 13, fontWeight: 700,
    border: `1px solid ${active ? C.primaryBorder : 'rgba(30,58,95,0.15)'}`,
    backgroundColor: active ? C.primaryAlpha : 'transparent',
    color: active ? C.primary : C.muted, cursor: 'pointer',
    display: 'inline-flex', alignItems: 'center',
  };
}

const ghostAction: React.CSSProperties = {
  padding: '6px 14px', borderRadius: 8, fontSize: 12, fontWeight: 600,
  border: `1px solid rgba(30,58,95,0.15)`, background: 'none',
  color: C.muted, cursor: 'pointer',
};

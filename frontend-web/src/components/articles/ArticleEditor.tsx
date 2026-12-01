'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import { AlertTriangle } from 'lucide-react';
import { useBeforeUnload } from './useBeforeUnload';
import { articlesApi, ArticlesApiError } from '@/lib/articles';
import { MarkdownEditor } from './MarkdownEditor';
import { SafeMarkdown } from './SafeMarkdown';
import { TagChipsMulti } from './TagChips';
import { ReferenceListEditor } from './ReferenceListEditor';
import { RulesPanel } from './RulesPanel';
import { CooldownBanner } from './CooldownBanner';
import { SubmitDialog } from './Dialogs';
import { C, card } from './tokens';
import { useCooldown } from '@/lib/articles/useCooldown';
import { validateStrict, validateLoose } from '@/lib/articles/validate';
import type { Article, ArticleContent, ArticleTag, ArticleReference } from '@/lib/articles/types';

interface ArticleEditorProps {
  mode: 'new' | 'edit';
  articleId?: string;
  onSaved: (article: Article) => void;
  onSubmitted: () => void;
}

export function ArticleEditor({ mode, articleId, onSaved, onSubmitted }: ArticleEditorProps) {
  const { remaining, active: cooldownActive, refresh: refreshCooldown } = useCooldown();

  const [title, setTitle] = useState('');
  const [summary, setSummary] = useState('');
  const [bodyMd, setBodyMd] = useState('');
  const [tags, setTags] = useState<ArticleTag[]>([]);
  const [refs, setRefs] = useState<ArticleReference[]>([{ title: '', url: '' }]);

  const [isMobile, setIsMobile] = useState(false);
  const [previewMode, setPreviewMode] = useState(false);
  const [saving, setSaving] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitOpen, setSubmitOpen] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [toast, setToast] = useState<{ msg: string; type?: 'error' | 'ok' } | null>(null);
  const [autoSavedAt, setAutoSavedAt] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [currentArticleId, setCurrentArticleId] = useState<string | undefined>(articleId);
  const [pendingRevision, setPendingRevision] = useState(false);

  const autoSaveTimer = useRef<ReturnType<typeof setInterval> | null>(null);

  useBeforeUnload(dirty);

  useEffect(() => {
    const check = () => setIsMobile(window.innerWidth < 820);
    check();
    window.addEventListener('resize', check);
    return () => window.removeEventListener('resize', check);
  }, []);

  // 載入既有文章
  useEffect(() => {
    if (mode === 'edit' && articleId) {
      articlesApi.getMine(articleId).then(article => {
        const src = article.open_revision;
        if (!src) {
          // 已公開文章，初始化為空修訂
          if (article.public_content) {
            setTitle(article.public_content.title);
            setSummary(article.public_content.summary);
            setBodyMd(article.public_content.body_md);
            setTags(article.public_content.tags);
            setRefs(article.public_content.refs.length ? article.public_content.refs : [{ title: '', url: '' }]);
          }
          return;
        }
        if (src.status === 'pending') {
          setPendingRevision(true);
          return;
        }
        setTitle(src.title);
        setSummary(src.summary);
        setBodyMd(src.body_md);
        setTags(src.tags);
        setRefs(src.refs.length ? src.refs : [{ title: '', url: '' }]);
      }).catch(() => setToast({ msg: '載入失敗', type: 'error' }));
    }
  }, [mode, articleId]);

  const getContent = useCallback((): ArticleContent => ({
    title, summary, body_md: bodyMd, tags, refs,
  }), [title, summary, bodyMd, tags, refs]);

  const markDirty = () => setDirty(true);

  const showToast = (msg: string, type: 'ok' | 'error' = 'ok') => {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 3000);
  };

  // 自動儲存（每 30 秒）
  useEffect(() => {
    autoSaveTimer.current = setInterval(async () => {
      if (!dirty || !title.trim()) return;
      await doSave(true);
    }, 30000);
    return () => { if (autoSaveTimer.current) clearInterval(autoSaveTimer.current); };
  }); // eslint-disable-line react-hooks/exhaustive-deps

  const doSave = async (silent = false) => {
    if (!silent) setSaving(true);
    const content = getContent();
    const errs = validateLoose(content);
    if (Object.keys(errs).length > 0) {
      setErrors(errs);
      if (!silent) setSaving(false);
      return;
    }
    try {
      let article: Article;
      if (!currentArticleId) {
        article = await articlesApi.createDraft(content);
        setCurrentArticleId(article.id);
        onSaved(article);
      } else {
        article = await articlesApi.saveRevision(currentArticleId, content) as Article;
      }
      setDirty(false);
      setErrors({});
      const now = new Date().toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit' });
      setAutoSavedAt(now);
      if (!silent) showToast('草稿已儲存');
    } catch (e) {
      if (!silent) showToast('儲存失敗', 'error');
    } finally {
      if (!silent) setSaving(false);
    }
  };

  const doSubmit = async () => {
    setSubmitting(true);
    try {
      // 先存再送審
      const content = getContent();
      let aid = currentArticleId;
      if (!aid) {
        const article = await articlesApi.createDraft(content);
        aid = article.id;
        setCurrentArticleId(aid);
        onSaved(article);
      } else {
        await articlesApi.saveRevision(aid, content);
      }
      await articlesApi.submit(aid);
      setDirty(false);
      setSubmitOpen(false);
      onSubmitted();
    } catch (e) {
      setSubmitOpen(false);
      if (e instanceof ArticlesApiError) {
        if (e.code === 'RATE_LIMITED') {
          refreshCooldown();
          showToast(`送審過於頻繁，請稍後再試`, 'error');
        } else if (e.code === 'VALIDATION_ERROR') {
          setErrors(e.extra?.fieldErrors ?? {});
          showToast('請修正標示的欄位後再送審', 'error');
        } else {
          showToast(e.message, 'error');
        }
      } else {
        showToast('送審失敗，請稍後再試', 'error');
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmitClick = () => {
    // 先做嚴格驗證
    const errs = validateStrict(getContent());
    if (Object.keys(errs).length > 0) {
      setErrors(errs);
      showToast('請修正標示的欄位後再送審', 'error');
      return;
    }
    setErrors({});
    setSubmitOpen(true);
  };

  if (pendingRevision) {
    return (
      <div style={{ ...card, padding: '32px', textAlign: 'center' }}>
        <p style={{ fontSize: 15, color: C.muted }}>此文章目前有待審中的修訂，請先「撤回」再繼續編輯。</p>
      </div>
    );
  }

  return (
    <>
      {/* Toast */}
      {toast && (
        <div style={{
          position: 'fixed', bottom: 24, left: '50%', transform: 'translateX(-50%)',
          backgroundColor: toast.type === 'error' ? 'rgba(239,68,68,0.9)' : '#0F1D3A',
          color: '#fff', padding: '12px 24px', borderRadius: 12,
          fontSize: 14, fontWeight: 600, zIndex: 300,
          boxShadow: '0 8px 32px rgba(15,29,58,0.25)',
        }}>
          {toast.msg}
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: isMobile ? 'column' : 'row', gap: 24, alignItems: 'flex-start' }}>
        {/* 左欄：編輯器 */}
        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 20 }}>
          {/* 已公開文章提示 */}
          {mode === 'edit' && currentArticleId && (
            <div style={{
              padding: '10px 16px', borderRadius: 10,
              backgroundColor: C.warningAlpha, border: `1px solid ${C.warningBorder}`,
              fontSize: 13, color: C.warning, fontWeight: 600,
              display: 'flex', alignItems: 'center', gap: 8,
            }}>
              <AlertTriangle size={15} strokeWidth={2.5} />
              修改後需重新審核；審核期間仍顯示目前公開版本
            </div>
          )}

          {/* 冷卻橫幅 */}
          <CooldownBanner remaining={remaining} />

          {/* 標題 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <label style={labelStyle}>標題</label>
              <span style={{ fontSize: 11, color: title.length > 70 ? C.warning : C.hint }}>
                {title.length} / 80
              </span>
            </div>
            <input
              type="text" value={title} maxLength={80}
              onChange={e => { setTitle(e.target.value); markDirty(); }}
              placeholder="請輸入文章標題（5–80 字）"
              style={inputStyle(!!errors.title)}
            />
            {errors.title && <span style={errStyle}>{errors.title}</span>}
          </div>

          {/* 摘要 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <label style={labelStyle}>摘要<span style={{ color: C.hint }}> （選填）</span></label>
              <span style={{ fontSize: 11, color: summary.length > 130 ? C.warning : C.hint }}>
                {summary.length} / 140
              </span>
            </div>
            <textarea
              value={summary} maxLength={140} rows={2}
              onChange={e => { setSummary(e.target.value); markDirty(); }}
              placeholder="簡短描述文章內容，不填時自動擷取內文前 120 字"
              style={{ ...inputStyle(!!errors.summary), resize: 'vertical' }}
            />
            {errors.summary && <span style={errStyle}>{errors.summary}</span>}
          </div>

          {/* 分類 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <label style={labelStyle}>分類 <span style={{ color: C.hint }}>（1–5 個）</span></label>
            <TagChipsMulti selected={tags} onChange={t => { setTags(t); markDirty(); }} />
            {errors.tags && <span style={errStyle}>{errors.tags}</span>}
          </div>

          {/* 內文 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {isMobile ? (
              <div style={{ display: 'flex', gap: 8, marginBottom: 4 }}>
                <button onClick={() => setPreviewMode(false)} style={tabBtn(!previewMode)}>編輯</button>
                <button onClick={() => setPreviewMode(true)} style={tabBtn(previewMode)}>預覽</button>
              </div>
            ) : (
              <label style={labelStyle}>內文</label>
            )}
            <MarkdownEditor
              value={bodyMd}
              onChange={v => { setBodyMd(v); markDirty(); }}
              previewMode={isMobile ? previewMode : false}
              error={errors.body_md}
            />
          </div>

          {/* 參考來源 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <label style={labelStyle}>參考來源 <span style={{ color: C.hint }}>（1–10 筆，需為 https:// 連結）</span></label>
            <ReferenceListEditor refs={refs} onChange={r => { setRefs(r); markDirty(); }} errors={errors} />
          </div>

          {/* 操作按鈕 */}
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
            <button
              onClick={() => doSave()}
              disabled={saving}
              style={{
                padding: '10px 24px', borderRadius: 10,
                border: `1px solid ${C.primaryBorder}`,
                backgroundColor: C.primaryAlpha, color: C.primary,
                fontSize: 14, fontWeight: 700, cursor: 'pointer',
                opacity: saving ? 0.6 : 1,
              }}
            >
              {saving ? '儲存中…' : '儲存草稿'}
            </button>

            <button
              onClick={handleSubmitClick}
              disabled={submitting || cooldownActive}
              style={{
                padding: '10px 24px', borderRadius: 10, border: 'none',
                backgroundColor: cooldownActive ? 'rgba(30,58,95,0.15)' : C.primary,
                color: cooldownActive ? C.hint : '#fff',
                fontSize: 14, fontWeight: 700, cursor: cooldownActive ? 'not-allowed' : 'pointer',
                opacity: submitting ? 0.6 : 1,
              }}
            >
              {submitting ? '送審中…' : cooldownActive ? `冷卻中 ${String(Math.floor(remaining / 60)).padStart(2, '0')}:${String(remaining % 60).padStart(2, '0')}` : '送出審核'}
            </button>

            {autoSavedAt && (
              <span style={{ fontSize: 12, color: C.hint }}>已自動儲存 {autoSavedAt}</span>
            )}
          </div>
        </div>

        {/* 右欄：桌面即時預覽 + 守則 */}
        {!isMobile && (
          <div style={{ width: 280, flexShrink: 0, display: 'flex', flexDirection: 'column', gap: 20, position: 'sticky', top: 100 }}>
            <RulesPanel />
            <div style={{ ...card, padding: '16px 20px' }}>
              <p style={{ fontSize: 12, fontWeight: 700, color: C.hint, margin: '0 0 10px' }}>即時預覽</p>
              {bodyMd ? (
                <div style={{ maxHeight: 400, overflowY: 'auto' }}>
                  <SafeMarkdown content={bodyMd} />
                </div>
              ) : (
                <p style={{ fontSize: 13, color: C.hint }}>內文將在此預覽</p>
              )}
            </div>
          </div>
        )}
        {isMobile && <RulesPanel />}
      </div>

      <SubmitDialog
        open={submitOpen}
        onClose={() => setSubmitOpen(false)}
        onConfirm={doSubmit}
        loading={submitting}
      />
    </>
  );
}

const labelStyle: React.CSSProperties = {
  fontSize: 13, fontWeight: 700, color: C.muted,
};

function inputStyle(hasError: boolean): React.CSSProperties {
  return {
    width: '100%', padding: '10px 14px', borderRadius: 10, fontSize: 14,
    border: `1px solid ${hasError ? 'rgba(239,68,68,0.5)' : 'rgba(30,58,95,0.15)'}`,
    backgroundColor: 'rgba(255,255,255,0.8)', color: C.text,
    outline: 'none', boxSizing: 'border-box',
  };
}

const errStyle: React.CSSProperties = { fontSize: 11, color: 'rgba(239,68,68,0.9)' };

function tabBtn(active: boolean): React.CSSProperties {
  return {
    padding: '7px 20px', borderRadius: 999, fontSize: 13, fontWeight: 700,
    border: `1px solid ${active ? C.primaryBorder : 'rgba(30,58,95,0.15)'}`,
    backgroundColor: active ? C.primaryAlpha : 'transparent',
    color: active ? C.primary : C.hint, cursor: 'pointer',
  };
}

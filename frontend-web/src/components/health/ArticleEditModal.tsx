'use client';

import { useState } from 'react';
import { X, Plus } from 'lucide-react';
import { articlesApi, ArticleDetail } from '@/lib/api/articles';
import { C } from '@shared/constants/theme';

interface Props {
  article: ArticleDetail | null;  // null = new article
  onSave: (updated: ArticleDetail) => void;
  onClose: () => void;
}

const inputStyle: React.CSSProperties = {
  padding: '10px 12px', borderRadius: 10, fontSize: 13, color: '#0F1D3A',
  border: '1.5px solid rgba(72,149,236,0.25)', backgroundColor: 'rgba(255,255,255,0.8)',
  outline: 'none', width: '100%', boxSizing: 'border-box', fontFamily: 'inherit',
};

export function ArticleEditModal({ article, onSave, onClose }: Props) {
  const isNew = article === null;
  const rev = article?.open_revision ?? article?.public_revision;

  const [title,   setTitle]   = useState(rev?.title   ?? '');
  const [summary, setSummary] = useState(rev?.summary ?? '');
  const [bodyMd,  setBodyMd]  = useState(rev?.body_md ?? '');
  const [tagList, setTagList] = useState<string[]>(rev?.tags ?? []);
  const [tagInput, setTagInput] = useState('');
  const [publish, setPublish] = useState(false);
  const [saving,  setSaving]  = useState(false);
  const [error,   setError]   = useState<string | null>(null);

  const MAX_TAGS = 8;

  const addTag = (raw: string) => {
    const t = raw.trim().replace(/,+$/, '').trim();
    if (!t) return;
    setTagList((prev) => {
      if (prev.some((x) => x.toLowerCase() === t.toLowerCase())) return prev;
      if (prev.length >= MAX_TAGS) return prev;
      return [...prev, t];
    });
    setTagInput('');
  };

  const removeTag = (t: string) => {
    setTagList((prev) => prev.filter((x) => x !== t));
  };

  const handleTagKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault();
      addTag(tagInput);
    } else if (e.key === 'Backspace' && tagInput === '' && tagList.length > 0) {
      setTagList((prev) => prev.slice(0, -1));
    }
  };

  const handleSave = async () => {
    if (!title.trim()) { setError('請填寫標題'); return; }
    setSaving(true);
    setError(null);

    try {
      let res: Response;

      if (isNew) {
        res = await articlesApi.create({ title, summary, body_md: bodyMd, tags: tagList, refs: [], publish });
      } else {
        // Always update the open revision content first
        const updateRes = await articlesApi.update(article!.id, { title, summary, body_md: bodyMd, tags: tagList });
        if (!updateRes.ok) {
          const data = await updateRes.json().catch(() => ({}));
          setError(data.detail ?? '儲存失敗');
          setSaving(false);
          return;
        }
        // If publish is checked, also fire the publish action
        if (publish) {
          res = await articlesApi.action(article!.id, 'publish');
        } else {
          res = updateRes;
        }
      }

      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        setError(data.detail ?? '儲存失敗');
        return;
      }
      const updated: ArticleDetail = await res.json();
      onSave(updated);
    } catch {
      setError('網路錯誤，請稍後再試');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      style={{
        position: 'fixed', inset: 0, zIndex: 1000,
        backgroundColor: 'rgba(15,29,58,0.45)', backdropFilter: 'blur(4px)',
        display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 20,
      }}
      onClick={onClose}
    >
      <div
        style={{
          backgroundColor: '#F0F6FF', borderRadius: 20, padding: '28px 28px 24px',
          width: '100%', maxWidth: 580, maxHeight: '90vh', overflowY: 'auto',
          boxShadow: '0 20px 60px rgba(15,29,58,0.22)',
          display: 'flex', flexDirection: 'column', gap: 16,
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <span style={{ fontSize: 16, fontWeight: 800, color: C.text }}>
            {isNew ? '新增文章' : '編輯文章'}
          </span>
          <button onClick={onClose} style={{ background: 'none', border: 'none', cursor: 'pointer', color: C.hint, fontSize: 20, lineHeight: 1 }}>✕</button>
        </div>

        {/* Title */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <label style={{ fontSize: 12, fontWeight: 700, color: C.hint }}>標題 <span style={{ color: '#E94C78' }}>*</span></label>
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="文章標題（最多 80 字）" maxLength={80} style={inputStyle} />
        </div>

        {/* Summary */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <label style={{ fontSize: 12, fontWeight: 700, color: C.hint }}>摘要（最多 140 字）</label>
          <textarea value={summary} onChange={(e) => setSummary(e.target.value)} rows={2} maxLength={140} placeholder="顯示在列表卡片上的簡短說明" style={{ ...inputStyle, resize: 'vertical', lineHeight: 1.6 }} />
        </div>

        {/* Body */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <label style={{ fontSize: 12, fontWeight: 700, color: C.hint }}>
            內文（支援 Markdown：<code style={{ fontSize: 11 }}># 標題</code>、<code style={{ fontSize: 11 }}>**粗體**</code>、<code style={{ fontSize: 11 }}>- 項目</code>）
          </label>
          <textarea value={bodyMd} onChange={(e) => setBodyMd(e.target.value)} rows={10} placeholder="文章正文…" style={{ ...inputStyle, resize: 'vertical', lineHeight: 1.65, fontFamily: 'monospace', fontSize: 12 }} />
        </div>

        {/* Tags */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <label style={{ fontSize: 12, fontWeight: 700, color: C.hint }}>
            標籤（輸入後按 Enter 加入，最多 {MAX_TAGS} 個）
          </label>
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              value={tagInput}
              onChange={(e) => setTagInput(e.target.value)}
              onKeyDown={handleTagKeyDown}
              onBlur={() => addTag(tagInput)}
              disabled={tagList.length >= MAX_TAGS}
              placeholder={tagList.length >= MAX_TAGS ? '已達標籤上限' : '例：心血管健康'}
              maxLength={20}
              style={{ ...inputStyle, flex: 1 }}
            />
            <button
              type="button"
              onClick={() => addTag(tagInput)}
              disabled={tagList.length >= MAX_TAGS}
              style={{
                display: 'inline-flex', alignItems: 'center', gap: 4,
                fontSize: 12, fontWeight: 700, color: '#fff',
                backgroundColor: tagList.length >= MAX_TAGS ? 'rgba(72,149,236,0.4)' : C.primary,
                border: 'none', borderRadius: 10, padding: '0 14px', cursor: 'pointer',
                fontFamily: 'inherit', flexShrink: 0,
              }}
            >
              <Plus size={13} strokeWidth={2.5} /> 加入
            </button>
          </div>

          {/* 已加入的標籤 chips */}
          {tagList.length > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 2 }}>
              {tagList.map((t) => (
                <span key={t} style={{
                  display: 'inline-flex', alignItems: 'center', gap: 5,
                  fontSize: 12, fontWeight: 700, color: C.primary,
                  backgroundColor: C.primaryAlpha,
                  border: `1px solid ${C.primaryBorder}`,
                  padding: '3px 6px 3px 10px', borderRadius: 99,
                }}>
                  {t}
                  <button
                    type="button"
                    onClick={() => removeTag(t)}
                    aria-label={`移除標籤 ${t}`}
                    style={{
                      display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
                      width: 16, height: 16, borderRadius: '50%',
                      border: 'none', cursor: 'pointer', padding: 0,
                      backgroundColor: 'rgba(72,149,236,0.18)', color: C.primary,
                      lineHeight: 1,
                    }}
                  >
                    <X size={10} strokeWidth={3} />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Publish toggle */}
        <label style={{ display: 'flex', alignItems: 'center', gap: 10, cursor: 'pointer' }}>
          <input type="checkbox" checked={publish} onChange={(e) => setPublish(e.target.checked)} style={{ width: 16, height: 16, accentColor: C.primary }} />
          <span style={{ fontSize: 13, fontWeight: 600, color: C.text }}>儲存後立即發布</span>
        </label>

        {/* Error */}
        {error && (
          <div style={{ fontSize: 12, color: '#E94C78', backgroundColor: 'rgba(233,76,120,0.08)', border: '1px solid rgba(233,76,120,0.25)', borderRadius: 8, padding: '8px 12px' }}>
            {error}
          </div>
        )}

        {/* Actions */}
        <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', marginTop: 4 }}>
          <button onClick={onClose} disabled={saving} style={{ padding: '9px 20px', borderRadius: 10, fontSize: 13, fontWeight: 700, cursor: 'pointer', backgroundColor: 'rgba(120,140,160,0.12)', color: C.hint, border: '1px solid rgba(120,140,160,0.25)', fontFamily: 'inherit' }}>
            取消
          </button>
          <button onClick={handleSave} disabled={saving} style={{ padding: '9px 20px', borderRadius: 10, fontSize: 13, fontWeight: 700, cursor: saving ? 'not-allowed' : 'pointer', backgroundColor: saving ? 'rgba(72,149,236,0.5)' : C.primary, color: '#fff', border: 'none', fontFamily: 'inherit' }}>
            {saving ? '儲存中…' : (isNew ? '新增' : '儲存')}
          </button>
        </div>
      </div>
    </div>
  );
}

import type { ArticleContent } from './types';
import { ARTICLE_TAGS } from './types';

function hasForbiddenContent(bodyMd: string): boolean {
  if (/<\s*[A-Za-z!/]/.test(bodyMd)) return true;
  if (bodyMd.includes('![')) return true;
  if (/javascript:/i.test(bodyMd)) return true;
  if (/data:/i.test(bodyMd)) return true;
  return false;
}

function isValidHttpsUrl(url: string): boolean {
  return /^https:\/\/[^\s]+$/.test(url);
}

/** 嚴格驗證（送審用）。回傳 {欄位: 錯誤訊息}，空物件表示通過。 */
export function validateStrict(content: Partial<ArticleContent>): Record<string, string> {
  const errors: Record<string, string> = {};

  const title = (content.title ?? '').trim();
  if (title.length < 5 || title.length > 80) {
    errors.title = '標題需為 5–80 字';
  }

  const summary = content.summary ?? '';
  if (summary.length > 140) {
    errors.summary = '摘要最多 140 字';
  }

  const bodyMd = content.body_md ?? '';
  if (bodyMd.length < 200 || bodyMd.length > 10000) {
    errors.body_md = '內文需為 200–10000 字';
  } else if (hasForbiddenContent(bodyMd)) {
    errors.body_md = '不支援 HTML 標籤、圖片語法或危險連結';
  }

  const tags = content.tags ?? [];
  if (tags.length < 1 || tags.length > 5 || tags.some(t => !ARTICLE_TAGS.includes(t as never))) {
    errors.tags = '請選擇 1–5 個分類';
  }

  const refs = content.refs ?? [];
  if (refs.length < 1 || refs.length > 10) {
    errors.refs = '請至少附 1 筆、最多 10 筆 https 參考來源';
  } else {
    refs.forEach((ref, i) => {
      if (!ref.title || ref.title.trim().length < 1 || ref.title.trim().length > 100) {
        errors[`refs[${i}].title`] = '來源標題需為 1–100 字';
      }
      if (!isValidHttpsUrl(ref.url)) {
        errors[`refs[${i}].url`] = '來源網址需為合法 https:// 連結';
      }
    });
  }

  return errors;
}

/** 寬鬆驗證（草稿儲存用）。只驗必要上限。 */
export function validateLoose(content: Partial<ArticleContent>): Record<string, string> {
  const errors: Record<string, string> = {};

  const title = (content.title ?? '').trim();
  if (!title) errors.title = '標題不可為空';
  else if (title.length > 80) errors.title = '標題最多 80 字';

  if ((content.summary ?? '').length > 140) errors.summary = '摘要最多 140 字';
  if ((content.body_md ?? '').length > 10000) errors.body_md = '內文最多 10000 字';

  const tags = content.tags ?? [];
  if (tags.length > 5 || tags.some(t => !ARTICLE_TAGS.includes(t as never))) {
    errors.tags = '分類超出範圍';
  }

  const refs = content.refs ?? [];
  if (refs.length > 10) {
    errors.refs = '來源最多 10 筆';
  } else {
    refs.forEach((ref, i) => {
      if (ref.url && !isValidHttpsUrl(ref.url)) {
        errors[`refs[${i}].url`] = '來源網址需為合法 https:// 連結';
      }
    });
  }

  return errors;
}

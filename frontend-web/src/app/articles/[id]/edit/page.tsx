'use client';

import { useParams, useRouter } from 'next/navigation';
import { ArticleEditor } from '@/components/articles/ArticleEditor';

export default function EditArticlePage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();

  return (
    <ArticleEditor
      mode="edit"
      articleId={id}
      onSaved={() => { /* 停在編輯頁 */ }}
      onSubmitted={() => router.replace('/articles/mine')}
    />
  );
}

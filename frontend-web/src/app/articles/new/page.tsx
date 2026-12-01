'use client';

import { useRouter } from 'next/navigation';
import { useAuth } from '@/lib/auth-context';
import { ArticleEditor } from '@/components/articles/ArticleEditor';
import { C } from '@/components/articles/tokens';

export default function NewArticlePage() {
  const { can } = useAuth();
  const router = useRouter();

  if (!can('article:edit_own')) {
    return (
      <div style={{ textAlign: 'center', padding: '60px 0', color: C.hint }}>
        您沒有撰寫文章的權限
      </div>
    );
  }

  return (
    <ArticleEditor
      mode="new"
      onSaved={article => router.replace(`/articles/${article.id}/edit`)}
      onSubmitted={() => router.replace('/articles/mine')}
    />
  );
}

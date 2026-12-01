'use client';

import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize';
import type { Components } from 'react-markdown';
import { C } from './tokens';

// 允許的 HTML 元素白名單（禁止 img、script、iframe、style）
const sanitizeSchema = {
  ...defaultSchema,
  tagNames: [
    'h2', 'h3', 'h4', 'p', 'ul', 'ol', 'li',
    'strong', 'em', 'del', 'blockquote',
    'code', 'pre', 'a',
    'table', 'thead', 'tbody', 'tr', 'th', 'td',
    'hr', 'br',
  ],
  attributes: {
    ...defaultSchema.attributes,
    a: ['href', 'title'],
    code: ['className'],
    '*': [],
  },
};

function SafeLink({
  href, children, ...props
}: React.AnchorHTMLAttributes<HTMLAnchorElement> & { href?: string }) {
  const safe = href && (href.startsWith('http://') || href.startsWith('https://'));
  if (!safe) return <span>{children}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer nofollow"
      style={{ color: C.primary }}
      {...props}
    >
      {children}
    </a>
  );
}

const components: Components = {
  // h1 在文章內降為 h2
  h1: ({ children, ...props }) => <h2 {...props}>{children}</h2>,
  a: SafeLink as Components['a'],
};

interface SafeMarkdownProps {
  content: string;
  className?: string;
}

export function SafeMarkdown({ content, className }: SafeMarkdownProps) {
  return (
    <div
      className={className}
      style={{
        fontSize: 15, lineHeight: 1.85, color: C.text,
        // prose 樣式
      }}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[[rehypeSanitize, sanitizeSchema]]}
        skipHtml
        components={components}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}

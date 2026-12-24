import { memo, useRef, type ComponentProps } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import rehypeHighlight from 'rehype-highlight';
import remarkBreaks from 'remark-breaks';
import remarkGfm from 'remark-gfm';
import { useCopy } from '../lib/hooks';
import { useMessages } from '../lib/i18n';

function CodeBlock({ children }: ComponentProps<'pre'>) {
  const t = useMessages();
  const pre = useRef<HTMLPreElement>(null);
  const { copied, copy } = useCopy();
  return (
    <div className="group relative">
      <pre ref={pre} className="code">
        {children}
      </pre>
      <button
        type="button"
        className="btn absolute top-1.5 right-1.5 px-2 py-0.5 opacity-70 group-hover:opacity-100 focus-visible:opacity-100"
        onClick={() => void copy(pre.current?.textContent ?? '')}
      >
        {copied ? t.copied : t.copy}
      </button>
    </div>
  );
}

/** Loading a remote image would tell its server that this chat is being read. */
function ImageName({ alt }: ComponentProps<'img'>) {
  return <span className="badge">{useMessages().message.image(alt ?? '')}</span>;
}

const components: Components = {
  pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
  // react-markdown empties addresses with an unsafe scheme such as javascript:.
  a: ({ href, children }) =>
    href ? (
      <a href={href} target="_blank" rel="noreferrer noopener">
        {children}
      </a>
    ) : (
      <span>{children}</span>
    ),
  img: ({ alt }) => <ImageName alt={alt} />,
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table>{children}</table>
    </div>
  ),
};

/** Raw HTML in a message is shown as text; react-markdown never inserts it into the page. */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkBreaks]} // chats rely on single line breaks
        rehypePlugins={[rehypeHighlight]}
        components={components}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});

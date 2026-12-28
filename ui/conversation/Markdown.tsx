import { isValidElement, type ReactNode } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Code } from './Code';
import classes from './Conversation.module.css';

const Outside = ({ href, children }: { href?: string; children: ReactNode }) =>
  href ? (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ) : (
    <span>{children}</span>
  );

const components: Components = {
  a: ({ href, children }) => <Outside href={href}>{children}</Outside>,
  img: ({ src, alt }) => (
    <Outside href={typeof src === 'string' ? src : undefined}>Image: {alt || 'no description'}</Outside>
  ),
  pre: ({ children }) => {
    if (!isValidElement<{ className?: string; children?: ReactNode }>(children)) return <pre>{children}</pre>;
    const language = children.props.className?.replace('language-', '');
    const text = String(children.props.children ?? '').replace(/\n$/, '');
    return <Code text={text} language={language} label={language ? `${language} code` : 'Code'} />;
  },
};

type Node = { type: string; depth?: number; children?: Node[] };

const underTheAuthor = () => (root: Node) => {
  const above: number[] = [];
  const place = (node: Node) => {
    if (node.type === 'heading') {
      while (above.length && above[above.length - 1] >= node.depth!) above.pop();
      above.push(node.depth!);
      node.depth = Math.min(3 + above.length, 6);
    }
    node.children?.forEach(place);
  };
  place(root);
};

export const Markdown = ({ text }: { text: string }) => (
  <div className={classes.markdown}>
    <ReactMarkdown remarkPlugins={[remarkGfm, underTheAuthor]} components={components}>
      {text}
    </ReactMarkdown>
  </div>
);

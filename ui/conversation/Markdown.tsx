import { VisuallyHidden } from '@mantine/core';
import { isValidElement, type ReactNode } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Code } from './Code';
import classes from './Conversation.module.css';

const WEB = /^(https?|mailto):/i;
const RUNS_CODE = /^(javascript|data|vbscript):/i;

const textOf = (node: ReactNode): string => {
  if (typeof node === 'string') return node;
  if (Array.isArray(node)) return node.map(textOf).join('');
  return isValidElement<{ children?: ReactNode }>(node) ? textOf(node.props.children) : '';
};

const decoded = (url: string) => {
  try {
    return decodeURI(url);
  } catch {
    return url;
  }
};

function Outside({ href, children }: { href?: string; children: ReactNode }) {
  if (!href || href.startsWith('#') || RUNS_CODE.test(href)) return <span>{children}</span>;
  if (WEB.test(href))
    return (
      <a href={href} target="_blank" rel="noreferrer">
        {children}
      </a>
    );
  const file = decoded(href);
  const named = [href, file].includes(textOf(children));
  return (
    <span>
      {!named && <>{children} </>}
      <code>{file}</code>
    </span>
  );
}

const asWritten = (url: string) => url;

const components: Components = {
  a: ({ href, children }) => <Outside href={href}>{children}</Outside>,
  img: ({ src, alt }) => (
    <Outside href={typeof src === 'string' ? src : undefined}>Image: {alt || 'no description'}</Outside>
  ),
  input: ({ checked }) => (
    <span>
      <span aria-hidden="true">{checked ? '☑' : '☐'}</span>
      <VisuallyHidden component="span">{checked ? 'Done: ' : 'Not done: '}</VisuallyHidden>
    </span>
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
    <ReactMarkdown remarkPlugins={[remarkGfm, underTheAuthor]} components={components} urlTransform={asWritten}>
      {text}
    </ReactMarkdown>
  </div>
);

import { Text, VisuallyHidden } from '@mantine/core';
import { memo, useId, useMemo, useRef, type ReactNode } from 'react';
import { entries, type Entry, type Message, type SavedEvent } from './events';
import { Markdown } from './Markdown';
import { ToolCall } from './ToolCall';
import { useLive } from './useLive';
import { usePinned } from './usePinned';
import { usePlace } from './usePlace';
import classes from './Conversation.module.css';

const UNLABELLED = new Set(['developer', 'agent']);

const AUTHORS: Record<string, string> = { developer: 'Developer', agent: 'Agent', session: 'Another session' };

const SPOKEN = 200;

const authorOf = ({ author }: Message) => AUTHORS[author ?? ''] ?? 'Author not recorded';

const when = (time: string) => time.slice(0, 16).replace('T', ' ');

const Said = memo(function Said({ message }: { message: Message }) {
  const { id, time, text, author = '' } = message;
  const name = useId();
  const said = authorOf(message);
  return (
    <article
      id={id}
      tabIndex={-1}
      className={author === 'developer' ? `${classes.message} ${classes.mine}` : classes.message}
      aria-labelledby={name}
    >
      <h3 id={name} className={classes.author}>
        {UNLABELLED.has(author) ? <VisuallyHidden component="span">{said}</VisuallyHidden> : said}{' '}
        <a href={`#${id}`} className={classes.time}>
          {when(time)}
        </a>
      </h3>
      <Markdown text={text} />
    </article>
  );
});

function Item({ entry }: { entry: Entry }) {
  if (entry.type === 'message') return <Said message={entry.message} />;
  if (entry.type === 'call') return <ToolCall action={entry.action} result={entry.result} />;
  return <p className={classes.note}>{entry.text}</p>;
}

function Announced({ fresh }: { fresh: SavedEvent[] }) {
  const messages = fresh.filter((event) => event.event === 'message');
  const last = messages.at(-1);
  return (
    <VisuallyHidden role="status" aria-label="New messages">
      {last && (
        <span key={last.id}>
          {messages.length > 1 ? `${messages.length} new messages, the last` : 'New message'} from {authorOf(last)}:{' '}
          {last.text.slice(0, SPOKEN)}
        </span>
      )}
    </VisuallyHidden>
  );
}

type Props = { source: string; name: string; children?: (events: SavedEvent[]) => ReactNode };

export function Conversation({ source, name, children }: Props) {
  const { events, fresh, problem } = useLive(source);
  const shown = useMemo(() => entries(events ?? []), [events]);
  const heading = useRef<HTMLHeadingElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const footer = useRef<HTMLDivElement>(null);
  const missing = usePlace(events?.length, heading, end);
  usePinned(footer);
  const id = useId();
  return (
    <section aria-labelledby={id} className={classes.conversation}>
      <h2 id={id} ref={heading} tabIndex={-1} className={classes.name}>
        Conversation of {name}
      </h2>
      <Announced fresh={fresh} />
      {!events && !problem && <Text role="status">Reading the conversation…</Text>}
      {!events && problem && <Text role="alert">The conversation can't be shown. {problem}</Text>}
      {missing && <Text role="status">No message at this address.</Text>}
      {events && !shown.length && <Text c="dimmed">Nothing saved yet.</Text>}
      {shown.map((entry) => (
        <Item key={entry.type === 'message' ? entry.message.id : entry.id} entry={entry} />
      ))}
      <div ref={end} />
      {events && problem && <Text role="alert">Showing what was last read. {problem}</Text>}
      <div ref={footer} className={classes.footer}>
        {children?.(events ?? [])}
      </div>
    </section>
  );
}

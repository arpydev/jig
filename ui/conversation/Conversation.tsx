import { Text } from '@mantine/core';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { entries, type Entry, type Message, type SavedEvent } from './events';
import { Markdown } from './Markdown';
import { ToolCall } from './ToolCall';
import { usePlace } from './usePlace';
import classes from './Conversation.module.css';

const AUTHORS: Record<string, string> = { developer: 'Developer', agent: 'Agent', session: 'Another session' };

const when = (time: string) => time.slice(0, 16).replace('T', ' ');

function Said({ message: { id, time, author, text } }: { message: Message }) {
  const name = useId();
  return (
    <article id={id} tabIndex={-1} className={classes.message} aria-labelledby={name}>
      <h3 id={name} className={classes.author}>
        {AUTHORS[author ?? ''] ?? 'Author not recorded'}{' '}
        <a href={`#${id}`} className={classes.time}>
          {when(time)}
        </a>
      </h3>
      <Markdown text={text} />
    </article>
  );
}

function Item({ entry }: { entry: Entry }) {
  if (entry.type === 'message') return <Said message={entry.message} />;
  if (entry.type === 'call') return <ToolCall action={entry.action} result={entry.result} />;
  return <p className={classes.note}>{entry.text}</p>;
}

function useOnce(source: string) {
  const [read, setRead] = useState<{ events?: SavedEvent[]; problem?: string }>({});
  useEffect(() => {
    let left = false;
    const load = async () => {
      const response = await fetch(source);
      if (!response.ok) return { problem: (await response.text()).trim() };
      return { events: ((await response.json()) as { events: SavedEvent[] }).events };
    };
    load().then(
      (found) => !left && setRead(found),
      () => !left && setRead({ problem: "jig ui isn't answering. Run `jig ui` again and open its new link." }),
    );
    return () => {
      left = true;
    };
  }, [source]);
  return read;
}

export function Conversation({ source, session }: { source: string; session: string }) {
  const { events, problem } = useOnce(source);
  const shown = useMemo(() => entries(events ?? []), [events]);
  const heading = useRef<HTMLHeadingElement>(null);
  const missing = usePlace(!!events, heading);
  const id = useId();
  return (
    <section aria-labelledby={id} className={classes.conversation}>
      <h2 id={id} ref={heading} tabIndex={-1} className={classes.name}>
        Conversation of {session}
      </h2>
      {!events && !problem && <Text role="status">Reading the conversation…</Text>}
      {problem && <Text role="alert">The conversation can't be shown. {problem}</Text>}
      {missing && <Text role="status">No message at this address.</Text>}
      {events && !shown.length && <Text c="dimmed">Nothing saved yet.</Text>}
      {shown.map((entry) => (
        <Item key={entry.type === 'message' ? entry.message.id : entry.id} entry={entry} />
      ))}
    </section>
  );
}

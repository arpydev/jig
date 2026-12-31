import { Button, Text, Textarea } from '@mantine/core';
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { PageLink } from '../shell/PageLink';
import classes from './ReplyBox.module.css';
import { useWords, type Box, type Message } from './useWords';

type Props = {
  folder: string;
  session: string;
  name: string;
  hrefOf: (session: string) => string;
  onOpen: (session: string) => void;
};

const NEAR = 80;

const stateOf = ({ messages }: Box, read?: boolean) => {
  if (messages.some(({ state }) => state === 'not read')) return 'Not read';
  if (messages.length) return 'On its way';
  return read ? 'Read' : '';
};

function useDraft(key: string) {
  const [text, setText] = useState(() => localStorage.getItem(key) ?? '');
  const write = (next: string) => {
    setText(next);
    if (next) localStorage.setItem(key, next);
    else localStorage.removeItem(key);
  };
  const clear = (sent: string) => {
    if ((localStorage.getItem(key) ?? '') === sent) write('');
  };
  return { text, write, clear };
}

function useShown(ready: boolean) {
  const shown = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = shown.current;
    const main = box?.closest('main');
    if (!ready || !box || !main || location.hash) return;
    const bottom = Math.min(innerHeight, main.getBoundingClientRect().bottom);
    if (box.getBoundingClientRect().top <= bottom + NEAR) box.scrollIntoView({ block: 'nearest' });
  }, [ready]);
  return shown;
}

function Sent({ message, onAgain }: { message: Message; onAgain?: () => void }) {
  const words = useId();
  const missed = message.state === 'not read';
  return (
    <li className={classes.sent}>
      <p id={words} className={classes.words}>
        {message.words}
      </p>
      <Text size="xs" c="dimmed">
        {missed ? 'Not read' : 'On its way'}
      </Text>
      {missed && onAgain && (
        <Button variant="default" size="xs" aria-describedby={words} onClick={onAgain}>
          Send again
        </Button>
      )}
    </li>
  );
}

export function ReplyBox({ folder, session, name, hrefOf, onOpen }: Props) {
  const { box, problem, read, refused, sending, send } = useWords(folder);
  const draft = useDraft(`jig-draft:${folder}`);
  const shown = useShown(!!box);
  const field = useRef<HTMLTextAreaElement>(null);
  const id = useId();
  const takes = !!box && box.takes !== 'no';
  const here = takes && box.session === session;
  const elsewhere = takes && !here ? box.session : null;

  const sendDraft = async () => {
    const { text } = draft;
    field.current?.focus();
    if (await send(text)) draft.clear(text);
  };
  const sendAgain = ({ id, words }: Message) => {
    field.current?.focus();
    void send(words, id);
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Enter' || !(event.ctrlKey || event.metaKey)) return;
    event.preventDefault();
    void sendDraft();
  };

  return (
    <div ref={shown} className={classes.box}>
      {!box && problem && <Text c="dimmed">The reply box can't be shown.</Text>}
      {elsewhere && (
        <Text size="sm">
          This session takes no more words.{' '}
          <PageLink className={classes.link} href={hrefOf(elsewhere)} onOpen={() => onOpen(elsewhere)}>
            Answer in the current session
          </PageLink>
        </Text>
      )}
      {box?.takes === 'no' && (
        <Text size="sm">
          No reply box: {box.why}. In a terminal: <code>{box.command}</code>
        </Text>
      )}
      {box && !elsewhere && box.messages.length > 0 && (
        <ul className={classes.messages} aria-label="Words sent">
          {box.messages.map((message) => (
            <Sent key={message.id} message={message} onAgain={here ? () => sendAgain(message) : undefined} />
          ))}
        </ul>
      )}
      <div role="status" aria-label="Message state" className={refused ? classes.refused : classes.state}>
        {box && !elsewhere ? refused || stateOf(box, read) : ''}
      </div>
      {here && (
        <>
          <Textarea
            id={id}
            ref={field}
            label={`${box.takes === 'reply' ? 'Reply to' : 'Interject in'} ${name}`}
            description="Ctrl+Enter sends"
            autosize
            minRows={2}
            maxRows={10}
            value={draft.text}
            onChange={(event) => draft.write(event.currentTarget.value)}
            onKeyDown={onKeyDown}
          />
          <Button
            className={classes.send}
            size="xs"
            aria-describedby={id}
            aria-disabled={sending}
            data-disabled={sending || undefined}
            onClick={() => void sendDraft()}
          >
            Send
          </Button>
        </>
      )}
    </div>
  );
}

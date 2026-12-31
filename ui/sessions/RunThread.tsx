import { Text } from '@mantine/core';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { dateOf, stateOf, waitsFor, type Run } from '../runs/runs';
import type { SavedSession } from '../runs/sessions';
import { useSaved, type Saved } from '../runs/useSaved';
import { Branch, Children, Row, Toggle, useBranch } from '../shell/SessionTree';
import classes from './Sessions.module.css';
import { threadOf, type Thread } from './thread';

export type ReadSessions = Saved<{ sessions: SavedSession[] }>;

type Props = {
  run: Run;
  source: string;
  selected?: string;
  onSelect: (session: string) => void;
  onRead: (read: ReadSessions) => void;
};

export const titleOf = ({ run, title }: Run) => (title ? `${run} ${title}` : run);

const detailsOf = (run: Run, first?: string) => {
  const waiting = run.sessions?.waiting ? `${run.sessions.waiting} waiting` : undefined;
  const needs = run.checkpoint ? waitsFor(run.checkpoint) : waiting;
  return [needs, first, dateOf(run)?.day].filter((detail) => detail !== undefined);
};

const reasonsToOpen = (run: Run, selected?: string) => {
  const waits = stateOf(run) === 'waiting' || !!run.sessions?.waiting;
  return [waits && 'waiting', selected && `chosen ${selected}`].filter((reason) => typeof reason === 'string');
};

const STARTS_CLOSED = ['finished', 'unknown'];

type Shown = { thread?: Thread; problem?: string; title: string; selected?: string; onSelect: Props['onSelect'] };

function Sessions({ thread, problem, title, ...shared }: Shown) {
  if (!thread)
    return problem ? (
      <Text size="sm" c="dimmed">
        The sessions can't be shown. {problem}
      </Text>
    ) : (
      <Text size="sm" role="status">
        Reading the sessions…
      </Text>
    );
  const { first, later } = thread;
  if (!first)
    return (
      <Text size="sm" c="dimmed">
        No sessions yet.
      </Text>
    );
  return (
    <>
      {first.children && <Children session={{ ...first, title }} {...shared} level={1} />}
      {later.length > 0 && <Branch sessions={later} label={`Later sessions of ${title}`} {...shared} level={2} />}
    </>
  );
}

export function RunThread({ run, source, selected, onSelect, onRead }: Props) {
  const state = stateOf(run);
  const [open, toggle] = useBranch(reasonsToOpen(run, selected), STARTS_CLOSED.includes(state));
  const [asked, setAsked] = useState<string>();
  const read: ReadSessions = useSaved(open || selected || asked ? source : undefined, state !== 'finished');
  const { data, problem } = read;
  const thread = useMemo(() => data && threadOf(data.sessions), [data]);
  const item = useRef<HTMLLIElement>(null);
  const inside = useId();
  const title = titleOf(run);
  const first = thread?.first?.id;

  useEffect(() => {
    if (selected) onRead({ data, problem });
  }, [selected, data, problem, onRead]);
  useEffect(() => {
    if (!asked || (!data && !problem)) return;
    setAsked(undefined);
    if (first && asked === location.pathname) onSelect(first);
  }, [asked, data, problem, first, onSelect]);
  useEffect(() => {
    if (selected && first) item.current?.querySelector('[aria-current]')?.scrollIntoView?.({ block: 'nearest' });
  }, [selected, first]);

  const openFirst = () => {
    if (first) onSelect(first);
    else {
      if (!open) toggle();
      setAsked(location.pathname);
    }
  };

  if (run.problem)
    return (
      <li className={classes.unreadable}>
        <Text size="sm" fw={600}>
          {title}
        </Text>
        <Text size="xs" c="var(--mantine-color-error)">
          Can't be read: {run.problem}
        </Text>
      </li>
    );
  return (
    <li ref={item} className={classes.run}>
      <Row
        session={{ id: first ?? '', title, state, details: detailsOf(run, thread?.first?.title) }}
        level={1}
        selected={selected}
        onSelect={openFirst}
      />
      <Toggle open={open} controls={inside} onToggle={toggle} what="sessions" under={title} compact />
      <div id={inside} hidden={!open} className={classes.inside}>
        {(open || thread) && <Sessions {...{ thread, problem, title, selected, onSelect }} />}
      </div>
    </li>
  );
}

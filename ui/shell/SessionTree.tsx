import { Group, Text, UnstyledButton, VisuallyHidden } from '@mantine/core';
import { useId, useState } from 'react';
import { KindBadge, StateBadge } from './Badges';
import type { RunState, TaskKind } from './labels';
import { duration, tokenCount } from './usage';
import classes from './SessionTree.module.css';

export type Session = {
  id: string;
  title: string;
  state: RunState;
  kind?: TaskKind;
  tokens?: number;
  seconds?: number;
  details?: string[];
  children?: Session[];
};

type Props = { sessions: Session[]; selected?: string; onSelect: (id: string) => void };

type Shared = Omit<Props, 'sessions'> & { level: number };

const under = (session: Session): Session[] => (session.children ?? []).flatMap((child) => [child, ...under(child)]);

function useOpenUntilClosedOrNewlyWaiting(waiting: string[]) {
  const [seen, setSeen] = useState<string[]>();
  if (seen) {
    const still = seen.filter((id) => waiting.includes(id));
    if (waiting.some((id) => !seen.includes(id))) setSeen(undefined);
    else if (still.length < seen.length) setSeen(still);
  }
  return [!seen, () => setSeen(seen ? undefined : waiting)] as const;
}

function Row({ session, level, selected, onSelect }: Shared & { session: Session }) {
  const details = session.details ?? [tokenCount(session.tokens), duration(session.seconds)];
  return (
    <UnstyledButton
      className={classes.row}
      aria-current={selected === session.id || undefined}
      onClick={() => onSelect(session.id)}
    >
      <Text span fw={600} size="sm" display="block">
        {session.title}
      </Text>
      <Group gap={6} mt={4}>
        <StateBadge state={session.state} />
        {session.kind && <KindBadge kind={session.kind} />}
        {details.map((detail) => (
          <Text key={detail} span size="xs" c="dimmed">
            {detail}
          </Text>
        ))}
      </Group>
      <VisuallyHidden component="span">, Level {level}</VisuallyHidden>
    </UnstyledButton>
  );
}

function Item({ session, ...shared }: Shared & { session: Session }) {
  const inside = under(session);
  const waiting = inside.filter(({ state }) => state === 'waiting').map(({ id }) => id);
  const working = inside.filter(({ state }) => state === 'in-session').length;
  const [open, toggle] = useOpenUntilClosedOrNewlyWaiting(waiting);
  const list = useId();
  return (
    <li>
      <Row session={session} {...shared} />
      {session.children && (
        <>
          <UnstyledButton className={classes.toggle} aria-expanded={open} aria-controls={list} onClick={toggle}>
            <span aria-hidden="true">{open ? '▾ ' : '▸ '}</span>
            {open ? 'Hide sessions' : 'Show sessions'}{' '}
            <VisuallyHidden component="span">
              under {session.title}
              {!open && ','}
            </VisuallyHidden>{' '}
            {!open && `${working} working, ${waiting.length} waiting`}
          </UnstyledButton>
          <Branch
            {...shared}
            id={list}
            hidden={!open}
            sessions={session.children}
            level={shared.level + 1}
            label={`Child sessions of ${session.title}`}
          />
        </>
      )}
    </li>
  );
}

type Listed = Shared & { sessions: Session[]; id?: string; hidden?: boolean; label?: string };

function Branch({ sessions, id, hidden, label, ...shared }: Listed) {
  return (
    <ul id={id} hidden={hidden} className={label ? classes.children : classes.tree} aria-label={label}>
      {sessions.map((session) => (
        <Item key={session.id} session={session} {...shared} />
      ))}
    </ul>
  );
}

export function SessionTree(props: Props) {
  if (props.sessions.length === 0)
    return (
      <Text size="sm" c="dimmed">
        No sessions yet.
      </Text>
    );
  return <Branch {...props} level={1} />;
}

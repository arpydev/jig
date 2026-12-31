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
  childrenAreAgents?: boolean;
};

type Props = { sessions: Session[]; selected?: string; onSelect: (id: string) => void };

type Shared = Omit<Props, 'sessions'> & { level: number };

const under = (session: Session): Session[] => (session.children ?? []).flatMap((child) => [child, ...under(child)]);

export function useBranch(reasonsToOpen: string[], startsClosed = false) {
  const [seen, setSeen] = useState<string[] | undefined>(startsClosed && !reasonsToOpen.length ? [] : undefined);
  if (seen) {
    const still = seen.filter((reason) => reasonsToOpen.includes(reason));
    if (reasonsToOpen.some((reason) => !seen.includes(reason))) setSeen(undefined);
    else if (still.length < seen.length) setSeen(still);
  }
  return [!seen, () => setSeen(seen ? undefined : reasonsToOpen)] as const;
}

export function Row({ session, level, selected, onSelect }: Shared & { session: Session }) {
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

type Toggled = { open: boolean; controls: string; onToggle: () => void; what: string; under: string; closed?: string; compact?: boolean };

export function Toggle({ open, controls, onToggle, what, under: title, closed, compact }: Toggled) {
  const shown = !open && closed;
  const words = `${open ? 'Hide' : 'Show'} ${what}`;
  return (
    <UnstyledButton className={compact ? classes.compact : classes.toggle} aria-expanded={open} aria-controls={controls} onClick={onToggle}>
      <span aria-hidden="true">{open ? '▾ ' : '▸ '}</span>
      {compact ? <VisuallyHidden component="span">{words}</VisuallyHidden> : words}{' '}
      <VisuallyHidden component="span">
        under {title}
        {shown && ','}
      </VisuallyHidden>{' '}
      {shown}
    </UnstyledButton>
  );
}

const agentsIn = ({ length }: Session[]) => (length === 1 ? '1 agent' : `${length} agents`);

export function Children({ session, ...shared }: Shared & { session: Session }) {
  const { title, children = [], childrenAreAgents: agents } = session;
  const inside = under(session);
  const waiting = inside.filter(({ state }) => state === 'waiting').map(({ id }) => id);
  const working = inside.filter(({ state }) => state === 'in-session').length;
  const chosen = inside.filter(({ id }) => agents && id === shared.selected).map(({ id }) => `chosen ${id}`);
  const [open, toggle] = useBranch([...waiting, ...chosen], agents);
  const list = useId();
  const counts = `${working} working, ${waiting.length} waiting`;
  return (
    <>
      <Toggle
        open={open}
        controls={list}
        onToggle={toggle}
        what={agents ? agentsIn(children) : 'sessions'}
        under={title}
        closed={agents && !working && !waiting.length ? undefined : counts}
      />
      <Branch
        {...shared}
        id={list}
        hidden={!open}
        sessions={children}
        level={shared.level + 1}
        label={`Child sessions of ${title}`}
      />
    </>
  );
}

function Item({ session, ...shared }: Shared & { session: Session }) {
  return (
    <li>
      <Row session={session} {...shared} />
      {session.children && <Children session={session} {...shared} />}
    </li>
  );
}

type Listed = Shared & { sessions: Session[]; id?: string; hidden?: boolean; label?: string };

export function Branch({ sessions, id, hidden, label, ...shared }: Listed) {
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

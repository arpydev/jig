import { Group, Text, UnstyledButton } from '@mantine/core';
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
  children?: Session[];
};

type Props = { sessions: Session[]; selected?: string; onSelect: (id: string) => void };

function Row({ session, selected, onSelect }: Omit<Props, 'sessions'> & { session: Session }) {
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
        <Text span size="xs" c="dimmed">
          {tokenCount(session.tokens)}
        </Text>
        <Text span size="xs" c="dimmed">
          {duration(session.seconds)}
        </Text>
      </Group>
    </UnstyledButton>
  );
}

function Branch({ sessions, label, ...rest }: Props & { label?: string }) {
  return (
    <ul className={label ? classes.children : classes.tree} aria-label={label}>
      {sessions.map((session) => (
        <li key={session.id}>
          <Row session={session} {...rest} />
          {session.children && (
            <Branch sessions={session.children} label={`Child sessions of ${session.title}`} {...rest} />
          )}
        </li>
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
  return <Branch {...props} />;
}

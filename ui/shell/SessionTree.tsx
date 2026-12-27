import { Group, Text, UnstyledButton } from '@mantine/core';
import { KindBadge, StateBadge } from './Badges';
import type { RunState, TaskKind } from './labels';
import { runTime, tokenCount } from './usage';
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
          {runTime(session.seconds)}
        </Text>
      </Group>
    </UnstyledButton>
  );
}

export function SessionTree({ sessions, ...rest }: Props) {
  return (
    <ul className={classes.tree}>
      {sessions.map((session) => (
        <li key={session.id}>
          <Row session={session} {...rest} />
          {session.children && (
            <ul className={classes.children} aria-label={`Child sessions of ${session.title}`}>
              {session.children.map((child) => (
                <li key={child.id}>
                  <Row session={child} {...rest} />
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}

import { Badge } from '@mantine/core';
import { RUN_STATES, type RunState, type TaskKind } from './labels';

export function StateBadge({ state }: { state: RunState }) {
  const { name, mark } = RUN_STATES.find(({ id }) => id === state)!;
  return (
    <Badge
      component="span"
      tt="none"
      c={`var(--jig-state-${state})`}
      bg={`var(--jig-state-${state}-fill)`}
      leftSection={<span aria-hidden="true">{mark}</span>}
    >
      {name}
    </Badge>
  );
}

export function KindBadge({ kind }: { kind: TaskKind }) {
  return (
    <Badge component="span" variant="outline" radius="sm" tt="none" c={`var(--jig-kind-${kind})`} bd="1px solid currentColor">
      {kind}
    </Badge>
  );
}

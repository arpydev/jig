import { Text } from '@mantine/core';
import type { ReactNode } from 'react';
import { stateOf } from '../runs/runs';
import type { SavedSession } from '../runs/sessions';
import { shownValue } from '../runs/status';
import { StateBadge } from '../shell/Badges';
import { tokenCount } from '../shell/usage';
import classes from './Sessions.module.css';
import { phasesOf } from './thread';

export function SessionDetails({ session, run }: { session: SavedSession; run: ReactNode }) {
  const { host, model, folder, context } = session;
  const facts: [string, ReactNode][] = [
    ['Run', run],
    ['Phase', shownValue(phasesOf(session))],
    ['State', <StateBadge state={stateOf(session)} />],
    ['Host', shownValue(host)],
    ['Model', shownValue(model)],
    ['Worktree', shownValue(folder)],
    ['Context size', shownValue(context === null ? null : tokenCount(context))],
    ['Session', session.session],
  ];
  return (
    <>
      <Text component="h2" size="sm" fw={600} mb="xs">
        Details
      </Text>
      <dl className={classes.facts}>
        {facts.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

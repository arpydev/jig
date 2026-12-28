import { Text } from '@mantine/core';
import { useId } from 'react';
import { SessionTree } from '../shell/SessionTree';
import classes from './Runs.module.css';
import { byPhase, type SavedSession } from './sessions';
import { useSaved } from './useSaved';

type Props = { source: string; selected?: string; onSelect: (id: string) => void };

function Phase({ name, ...tree }: Parameters<typeof SessionTree>[0] & { name: string }) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <h3 id={id} className={classes.phase}>
        {name}
      </h3>
      <SessionTree {...tree} />
    </section>
  );
}

export function RunSessions({ source, selected, onSelect }: Props) {
  const { data, problem } = useSaved<{ sessions: SavedSession[] }>(source);
  const id = useId();
  const tree = { selected, onSelect };
  return (
    <section aria-labelledby={id} className={classes.group}>
      <h2 id={id} className={classes.name}>
        Sessions
      </h2>
      {!data && !problem && <Text role="status">Reading the sessions…</Text>}
      {!data && problem && <Text c="dimmed">The sessions can't be shown. {problem}</Text>}
      {data && !data.sessions.length && <SessionTree sessions={[]} {...tree} />}
      {byPhase(data?.sessions ?? []).map(([name, sessions]) => (
        <Phase key={name} name={name} sessions={sessions} {...tree} />
      ))}
    </section>
  );
}

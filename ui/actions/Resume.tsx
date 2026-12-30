import { Button } from '@mantine/core';
import classes from './Resume.module.css';
import { useAction, type Action } from './useAction';

type Props = { folder: string; run: string; unfinished: boolean };

const words = (action: Action, run: string) => {
  if (action.state === 'idle') return '';
  if (action.state === 'running') return `Resuming run ${run}…`;
  return action.said || 'The command said nothing.';
};

export function Resume({ folder, run, unfinished }: Props) {
  const { action, press } = useAction(folder, 'resume');
  const running = action.state === 'running';
  if (!unfinished && action.state === 'idle') return null;
  return (
    <div className={classes.action}>
      <Button variant="default" size="xs" aria-disabled={running} data-disabled={running || undefined} onClick={() => void press()}>
        Resume run {run}
      </Button>
      <div
        role="status"
        aria-label="Resume result"
        className={action.state === 'done' && !action.ok ? classes.refused : classes.said}
      >
        {words(action, run)}
      </div>
    </div>
  );
}

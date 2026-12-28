export const RUN_STATES = [
  { id: 'in-session', name: 'In session', mark: '●' },
  { id: 'waiting', name: 'Waiting', mark: '◆' },
  { id: 'ready', name: 'Ready', mark: '▶' },
  { id: 'finished', name: 'Finished', mark: '✓' },
  { id: 'unknown', name: 'Unknown', mark: '?' },
] as const;

export const TASK_KINDS = ['feature', 'fix', 'refactor', 'docs', 'chore'] as const;

export type RunState = (typeof RUN_STATES)[number]['id'];
export type TaskKind = (typeof TASK_KINDS)[number];

import { RUN_STATES, type RunState } from '../shell/labels';

export type Checkpoint = { phase?: string; checkpoint?: string; ticket?: string };

export type Run = {
  run: string;
  kind: 'ticket' | 'spec';
  title: string | null;
  state: string;
  phase: string | null;
  progress: { merged: number; tickets: number } | null;
  owner: { host?: string | null; branch?: string | null; worktree?: string | null } | null;
  checkpoint: Checkpoint | null;
  sessions: { working: number; waiting: number } | null;
  started: string | null;
  finished: string | null;
  problem: string | null;
};

export type Filters = { find: string; kind: string; state: string; from: string; to: string; view: 'list' | 'state' };

export const EVERYTHING: Filters = { find: '', kind: '', state: '', from: '', to: '', view: 'list' };

export const KINDS = { ticket: 'Ticket run', spec: 'Spec run' };

const DASHBOARD: RunState[] = ['waiting', 'in-session', 'ready', 'unknown', 'finished'];

export const stateOf = ({ state }: Pick<Run, 'state'>): RunState =>
  RUN_STATES.find(({ id }) => id === state)?.id ?? 'unknown';

const day = (saved: string | null) => {
  if (!saved) return undefined;
  if (/^\d{4}-\d{2}-\d{2}$/.test(saved)) return saved;
  const time = new Date(saved);
  if (Number.isNaN(time.getTime())) return undefined;
  const two = (part: number) => String(part).padStart(2, '0');
  return `${time.getFullYear()}-${two(time.getMonth() + 1)}-${two(time.getDate())}`;
};

export const dateOf = (run: Run) => {
  const started = day(run.started);
  const finished = day(run.finished);
  if (started) return { day: started, name: 'Started' };
  return finished ? { day: finished, name: 'Finished' } : undefined;
};

const holds = (run: Run, words: string) => {
  const text = [run.run, run.title, run.phase, run.owner?.branch].join(' ').toLowerCase();
  return words
    .toLowerCase()
    .split(/\s+/)
    .every((word) => text.includes(word));
};

const inDates = (run: Run, { from, to }: Filters) => {
  if (!from && !to) return true;
  const on = dateOf(run)?.day;
  return on !== undefined && on >= from && (!to || on <= to);
};

const matches = (run: Run, filters: Filters) =>
  (!filters.kind || run.kind === filters.kind) &&
  (!filters.state || stateOf(run) === filters.state) &&
  holds(run, filters.find);

export const filtered = (runs: Run[], filters: Filters) => {
  const found = runs.filter((run) => matches(run, filters));
  const shown = found.filter((run) => inDates(run, filters));
  return { shown, undated: found.filter((run) => !shown.includes(run) && !dateOf(run)).length };
};

export const byState = (runs: Run[], only: string) =>
  DASHBOARD.filter((state) => !only || state === only).map((state) => ({
    state,
    name: RUN_STATES.find(({ id }) => id === state)!.name,
    runs: runs.filter((run) => stateOf(run) === state),
  }));

export const filtersIn = (search: string): Filters => {
  const asked = new URLSearchParams(search);
  const read = (key: keyof Filters) => asked.get(key) ?? '';
  const known = (key: 'kind' | 'state', names: string[]) => (names.includes(read(key)) ? read(key) : '');
  const date = (key: 'from' | 'to') => (/^\d{4}-\d{2}-\d{2}$/.test(read(key)) ? read(key) : '');
  return {
    find: read('find'),
    kind: known('kind', Object.keys(KINDS)),
    state: known(
      'state',
      RUN_STATES.map(({ id }) => id),
    ),
    from: date('from'),
    to: date('to'),
    view: read('view') === 'state' ? 'state' : 'list',
  };
};

export const searchFor = (filters: Filters) => {
  const set = Object.entries(filters).filter(([key, value]) => value !== EVERYTHING[key as keyof Filters]);
  return set.length ? `?${new URLSearchParams(set)}` : '';
};

export const progressOf = ({ kind, phase, progress }: Run) => {
  const at = phase ? `${kind === 'spec' ? 'Step' : 'Phase'}: ${phase}` : undefined;
  const merged = progress ? `${progress.merged} of ${progress.tickets} tickets merged` : undefined;
  return [at, merged].filter(Boolean).join(', ') || 'Phase not recorded';
};

export const waitsFor = (checkpoint: Checkpoint) => {
  if (checkpoint.phase) return `Needs your yes to start the ${checkpoint.phase} phase`;
  if (checkpoint.ticket) return `Needs your yes to merge ticket ${checkpoint.ticket}`;
  if (checkpoint.checkpoint === 'pr-ready') return 'Needs your yes to mark the pull request ready';
  return `Needs your yes at the ${checkpoint.checkpoint ?? 'next'} checkpoint`;
};

export const sessionsOf = (run: Run) =>
  run.sessions
    ? `${run.sessions.working} working, ${run.sessions.waiting} waiting`
    : 'Working and waiting sessions not known';

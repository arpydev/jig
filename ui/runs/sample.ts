import type { Run } from './runs';
import type { SavedSession } from './sessions';
import type { SpecStatus, TicketStatus } from './status';

export const run = (name: string, more: Partial<Run> = {}): Run => ({
  run: name,
  kind: 'ticket',
  title: null,
  state: 'in-session',
  phase: 'build',
  progress: null,
  owner: { host: 'claude', branch: `work/${name}`, worktree: `/work/${name}` },
  checkpoint: null,
  sessions: { working: 1, waiting: 0 },
  started: null,
  finished: null,
  problem: null,
  ...more,
});

const spec = (name: string, more: Partial<Run> = {}) =>
  run(name, { kind: 'spec', phase: 'tickets', progress: { merged: 2, tickets: 5 }, ...more });

const none = { working: 0, waiting: 0 };

export const runs: Run[] = [
  run('41', { title: 'Show the basket total', started: '2026-12-20T12:00:00Z' }),
  run('42', {
    title: 'Fix the login form',
    state: 'waiting',
    phase: 'plan',
    checkpoint: { phase: 'build' },
    sessions: { working: 2, waiting: 1 },
    started: '2026-12-22T12:00:00Z',
  }),
  run('43', { state: 'ready', phase: 'verify', sessions: none, started: '2026-12-24T12:00:00Z' }),
  run('44', { state: 'finished', phase: 'retro', sessions: none, finished: '2026-12-26' }),
  run('45', { state: 'unknown', owner: null, sessions: null }),
  spec('checkout', { sessions: { working: 3, waiting: 0 }, started: '2026-12-21T12:00:00Z' }),
  spec('search', {
    state: 'waiting',
    checkpoint: { checkpoint: 'merge', ticket: '7' },
    sessions: { working: 0, waiting: 1 },
  }),
  spec('accounts', { state: 'finished', sessions: none, finished: '2026-12-10T12:00:00Z' }),
  spec('stopped', { state: 'unknown', sessions: null }),
  run('cut', {
    state: 'unknown',
    phase: null,
    owner: null,
    sessions: null,
    problem: '/runs/cut-implement.json is not valid JSON',
  }),
];

const NOT = 'not recorded';

const unrecorded = { phases: [], host: null, model: null, folder: null, context: null };

export const saved = (session: string, more: Partial<SavedSession> = {}): SavedSession => ({
  session,
  parent: null,
  state: 'finished',
  ...unrecorded,
  ...more,
});

export const sessionList: SavedSession[] = [
  saved('grill', {
    phases: ['grill', 'plan'],
    host: 'claude',
    model: 'opus',
    folder: '/work/42',
    context: 182_400,
  }),
  saved('build', { phases: ['build'], host: 'codex', state: 'in-session' }),
  saved('helper', { parent: 'build', state: 'in-session' }),
  saved('explore', { parent: 'helper', state: 'in-session' }),
  saved('stray'),
];

export const ticketStatus = (more: Partial<TicketStatus> = {}): TicketStatus => ({
  run: '42',
  autonomyLevel: 1,
  kind: 'ticket',
  branch: 'work/42',
  worktree: '/work/42',
  phase: 'plan',
  stage: 'A',
  host: 'claude',
  nextHost: 'codex',
  finished: null,
  phases: [
    { id: 'grill', state: 'done' },
    { id: 'plan', state: 'current' },
    { id: 'build', state: 'pending' },
  ],
  approvals: [{ checkpoint: 'plan' }],
  next: [{ action: 'start-session', phase: 'plan' }],
  records: { handoff: '/runs/42-handoff.md', frictionLog: '/runs/42.md' },
  settings: { checks: { command: './check.sh', slow: [] }, implementers: 2 },
  startCommit: 'aaa111',
  endCommit: NOT,
  ...more,
});

export const specStatus: SpecStatus = {
  run: 'search',
  autonomyLevel: 0,
  kind: 'spec',
  branch: 'integration/search',
  worktree: null,
  tickets: [
    {
      id: '6',
      title: 'Index the shop',
      status: 'blocked',
      blockedBy: [],
      waitingFor: [],
      behindBlocked: false,
      blockedWhy: 'needs a decision',
      branch: 'work/6',
      worktree: '/work/6',
    },
    {
      id: '7',
      title: 'Search box',
      status: 'pending',
      blockedBy: ['5', '6'],
      waitingFor: ['6'],
      behindBlocked: true,
      blockedWhy: null,
      branch: null,
      worktree: null,
    },
  ],
  steps: [
    { id: 'explore', label: '2: exploration', state: 'skipped', reason: 'small' },
    { id: 'tickets', label: '4-6: every ticket', state: 'pending', reason: null },
  ],
  notes: [{ kind: 'open', text: 'Ask about <b>synonyms</b>' }],
  approvals: [{ checkpoint: 'merge', ticket: '7' }],
  next: [{ action: 'merge', ticket: '7' }],
  records: { agents: '/runs/search-agents.md', decisions: '/runs/search-decisions.md', frictionLog: '/runs/search.md' },
  settings: NOT,
  startCommit: NOT,
  endCommit: NOT,
};

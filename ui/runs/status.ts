type Action = { action: string; ticket?: string; step?: string; phase?: string };

export type SpecTicket = {
  id: string;
  title: string;
  status: string;
  blockedBy: string[];
  waitingFor: string[];
  behindBlocked: boolean;
  blockedWhy: string | null;
  branch: string | null;
  worktree: string | null;
};

type Common = {
  run: string;
  autonomyLevel: number;
  branch: string | null;
  worktree: string | null;
  approvals: { checkpoint: string; ticket?: string }[];
  next: Action[];
  records: Record<string, string>;
  settings: unknown;
  startCommit: unknown;
  endCommit: unknown;
};

export type TicketStatus = Common & {
  kind: 'ticket';
  phase: string;
  stage: string;
  host: string | null;
  nextHost: string | null;
  finished: string | null;
  phases: { id: string; state: string }[];
};

export type SpecStatus = Common & {
  kind: 'spec';
  tickets: SpecTicket[];
  steps: { id: string; label: string; state: string; reason: string | null }[];
  notes: { kind: string; text: string }[];
};

export type Status = TicketStatus | SpecStatus;

export const MISSING = 'not recorded';

export const shownValue = (value: unknown): string => {
  if (value === null || value === undefined || value === '') return MISSING;
  return typeof value === 'string' ? value : JSON.stringify(value);
};

export const flat = (value: unknown, name = ''): [string, string][] => {
  const nested = typeof value === 'object' && value !== null && !Array.isArray(value) && Object.keys(value).length > 0;
  if (!nested) return [[name, shownValue(value)]];
  return Object.entries(value).flatMap(([key, inner]) => flat(inner, name ? `${name}.${key}` : key));
};

export const nextText = ({ action, ticket, step, phase }: Action) => {
  const on = [ticket && `ticket ${ticket}`, step, phase && `${phase} phase`].filter(Boolean).join(', ');
  const words = action.replaceAll('-', ' ');
  return on ? `${words}: ${on}` : words;
};

export const approvalText = ({ checkpoint, ticket }: { checkpoint: string; ticket?: string }) =>
  ticket ? `${checkpoint}, ticket ${ticket}` : checkpoint;

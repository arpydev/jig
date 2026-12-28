import type { Session } from '../shell/SessionTree';
import { tokenCount } from '../shell/usage';
import { stateOf } from './runs';
import { MISSING } from './status';

export type SavedSession = {
  session: string;
  parent: string | null;
  state: string;
  phases: string[];
  host: string | null;
  model: string | null;
  folder: string | null;
  context: number | null;
};

const NO_PHASE = 'Phase not recorded';

const details = ({ phases, host, model, folder, context }: SavedSession) => [
  `Phase: ${phases.join(', ') || MISSING}`,
  `Host: ${host ?? MISSING}`,
  `Model: ${model ?? MISSING}`,
  `Worktree: ${folder ?? MISSING}`,
  `Context: ${context === null ? MISSING : tokenCount(context)}`,
];

export const byPhase = (all: SavedSession[]) => {
  const nodes = new Map<string, Session>(
    all.map((each) => [
      each.session,
      { id: each.session, title: each.session, state: stateOf(each), details: details(each) },
    ]),
  );
  const groups = new Map<string, Session[]>();
  for (const { session, parent, phases } of all) {
    const node = nodes.get(session)!;
    const above = parent === null ? undefined : nodes.get(parent);
    if (above) (above.children ??= []).push(node);
    else {
      const name = phases[0] ?? NO_PHASE;
      groups.set(name, [...(groups.get(name) ?? []), node]);
    }
  }
  return [...groups];
};

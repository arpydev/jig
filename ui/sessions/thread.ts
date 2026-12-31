import { stateOf } from '../runs/runs';
import type { SavedSession } from '../runs/sessions';
import type { Session } from '../shell/SessionTree';

export type Thread = { first?: Session; later: Session[] };

export const shortId = (id: string) => id.replace(/^agent-/, '').slice(0, 8);

const isStep = ({ parent, phases }: SavedSession) => parent === null || phases.length > 0;

export const phasesOf = ({ phases }: SavedSession) => {
  const names = phases.join(', ');
  return names && names[0].toUpperCase() + names.slice(1);
};

export const nameOf = (session: SavedSession) => {
  const role = phasesOf(session) || (isStep(session) ? 'Session' : 'Agent');
  return `${role} · ${shortId(session.session)}`;
};

export const threadOf = (all: SavedSession[]): Thread => {
  const nodes = new Map<string, Session>(
    all.map((each) => [
      each.session,
      { id: each.session, title: nameOf(each), state: stateOf(each), details: [], childrenAreAgents: true },
    ]),
  );
  const steps: Session[] = [];
  for (const each of all) {
    const node = nodes.get(each.session)!;
    const above = isStep(each) ? undefined : nodes.get(each.parent!);
    if (above) (above.children ??= []).push(node);
    else steps.push(node);
  }
  const [first, ...later] = steps;
  return { first, later };
};

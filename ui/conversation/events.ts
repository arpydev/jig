export type SavedEvent = { id: string; time: string } & (
  | { event: 'message'; text: string; author?: string }
  | { event: 'action'; call: string; kind: string; detail: string; change?: { old: string; new: string } }
  | { event: 'result'; call: string; failed: boolean; text: string; shortened: boolean; line?: number }
  | { event: 'started'; by: string }
  | { event: 'gap' | 'failed'; reason: string }
  | { event: 'finished' }
);

type Of<Name> = Extract<SavedEvent, { event: Name }>;

export type Message = Of<'message'>;
export type Action = Of<'action'>;
export type Result = Of<'result'>;

export type Entry =
  | { type: 'message'; message: Message }
  | { type: 'call'; id: string; action?: Action; result?: Result }
  | { type: 'note'; id: string; text: string };

const note = (event: Of<'started' | 'gap' | 'failed'>) => {
  if (event.event === 'started') return `Started by session ${event.by}.`;
  return `${event.event === 'gap' ? 'Not read' : 'Failed'}: ${event.reason}`;
};

export const entries = (events: SavedEvent[]) => {
  const all: Entry[] = [];
  const calls = new Map<string, Extract<Entry, { type: 'call' }>>();
  const callOf = (id: string) => {
    let call = calls.get(id);
    if (!call) {
      call = { type: 'call', id };
      calls.set(id, call);
      all.push(call);
    }
    return call;
  };
  for (const event of events) {
    if (event.event === 'message') all.push({ type: 'message', message: event });
    else if (event.event === 'action') callOf(event.call).action = event;
    else if (event.event === 'result') callOf(event.call).result = event;
    else if (event.event !== 'finished') all.push({ type: 'note', id: event.id, text: note(event) });
  }
  return all;
};

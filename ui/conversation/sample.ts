import type { Result, SavedEvent } from './events';

const at = (minute: number) => `2026-12-28T10:${String(minute).padStart(2, '0')}:00Z`;

const said = (id: string, minute: number, text: string, author?: string): SavedEvent => ({
  id,
  time: at(minute),
  event: 'message',
  text,
  author,
});

const command = (call: string, minute: number, detail: string): SavedEvent => ({
  id: call,
  time: at(minute),
  event: 'action',
  call,
  kind: 'command',
  detail,
});

const answer = (call: string, minute: number, text: string, failed = false): Result => ({
  id: `${call}:result`,
  time: at(minute),
  event: 'result',
  call,
  failed,
  text,
  shortened: false,
});

const HOSTILE = '<script>steal()</script> <img src="https://example.com/a.png" onerror="steal()">';

export const events: SavedEvent[] = [
  said('m1:0', 0, 'Build **search**.\n\n[image not saved]', 'developer'),
  said(
    'm2:0',
    1,
    '## Plan\n\n| step | state |\n|---|---|\n| one | done |\n\n```rust\nfn main() {}\n```',
    'agent',
  ),
  said('m3:0', 2, `${HOSTILE}\n\n![a tracker](https://example.com/x.png) [run](javascript:steal())`, 'session'),
  said('m4:0', 3, 'no marks'),
  command('c1', 4, 'cargo test'),
  answer('c1', 5, 'test result: ok. 12 passed'),
  command('c2', 6, 'false'),
  answer('c2', 7, 'exit 1', true),
  command('c3', 8, 'sleep 60'),
  command('c4', 9, 'cat page.html'),
  { ...answer('c4', 10, HOSTILE), shortened: true },
  {
    id: 'e1',
    time: at(11),
    event: 'action',
    call: 'e1',
    kind: 'edit',
    detail: 'src/app.rs',
    change: { old: 'fn main() {\n    old();\n}', new: 'fn main() {\n    new();\n}' },
  },
  { ...answer('e1', 12, 'updated'), line: 12 },
  { id: 'e2', time: at(13), event: 'action', call: 'e2', kind: 'edit', detail: 'old.rs' },
  { id: 'g1', time: at(14), event: 'gap', reason: "a row can't be read" },
  { id: 'x1', time: at(15), event: 'failed', reason: 'the app stopped' },
  { id: 'f1', time: at(15), event: 'finished' },
];

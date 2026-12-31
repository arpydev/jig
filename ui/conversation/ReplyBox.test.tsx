import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { run, saved, ticketStatus } from '../runs/sample';
import { EVERY } from '../runs/useSaved';
import { App } from '../shell/App';

const HOME = '/p/sample-app/';
const KEY = '0123456789abcdef0123456789abcdef';
const BUILD = 'build-session';
const GRILL = 'grill-session';
const MOVED = 'the run has moved on from the question these words answer, so they were not sent';

type Message = { id: string; words: string; state: 'on its way' | 'not read' };

const takes = (change: object = {}) => ({
  takes: 'reply',
  question: { launch: 'launch-1', turn: 1 },
  session: BUILD,
  why: null,
  command: null,
  messages: [] as Message[],
  ...change,
});
const message = (state: Message['state'], words = 'why that way?', id = 'm1') => ({ id, words, state });

let box: ReturnType<typeof takes>;
let said: object[];
let answer: (body: { words: string }) => Response;
let sent: { headers: unknown; body: object }[];

const json = (body: object) => new Response(JSON.stringify(body), { status: 200 });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  box = takes();
  said = [];
  sent = [];
  answer = ({ words }) => {
    box = { ...box, messages: [message('on its way', words)] };
    return json(box);
  };
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const path = url.slice(HOME.length);
    if (init?.method === 'POST') {
      expect(path).toBe('runs/42/words');
      const body = JSON.parse(init.body as string);
      sent.push({ headers: init.headers, body });
      return answer(body);
    }
    const files: Record<string, object> = {
      'runs.json': { runs: [run('42', { state: 'waiting' })] },
      'runs/42/status.json': ticketStatus(),
      'runs/42/sessions.json': { sessions: [saved(GRILL, { phases: ['grill'] }), saved(BUILD, { phases: ['build'] })] },
      [`runs/42/sessions/${BUILD}.json`]: { session: BUILD, after: null, events: said },
      [`runs/42/sessions/${GRILL}.json`]: { session: GRILL, after: null, events: [] },
      'runs/42/words.json': box,
    };
    return path in files ? json(files[path]) : new Response('nothing saved there', { status: 404 });
  });
});
afterEach(() => void vi.useRealTimers());

const open = (session = BUILD) => {
  history.replaceState(null, '', `${HOME}runs/42/sessions/${session}#key=${KEY}`);
  return render(<App />);
};
const user = () => userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
const later = () => act(() => vi.advanceTimersByTimeAsync(EVERY + 10));
const field = (name = /^Reply to /) => screen.findByRole<HTMLTextAreaElement>('textbox', { name });
const send = () => screen.getByRole('button', { name: 'Send' });
const state = () => screen.getByRole('status', { name: 'Message state' }).textContent;
const again = () => screen.queryByRole('button', { name: 'Send again' });

const violations = async () => {
  const found = await axe.run(document.body, { rules: { 'color-contrast': { enabled: false } } });
  return found.violations.map(({ id, nodes }) => `${id}: ${nodes[0].html}`);
};

const tabTo = async (keys: ReturnType<typeof user>, control: () => HTMLElement) => {
  for (let step = 0; step < 40 && document.activeElement !== control(); step += 1) await keys.tab();
  expect(document.activeElement).toBe(control());
};

describe('replying by keyboard', () => {
  it('is reached by tabbing, sends on Enter but not Shift+Enter, and keeps focus while the words are on their way', async () => {
    open();
    const keys = user();
    const text = await field();
    await tabTo(keys, () => text);
    expect(document.getElementById(text.getAttribute('aria-describedby')!)?.textContent).toBe(
      'Enter sends, Shift+Enter adds a line',
    );
    await keys.keyboard('why that{Shift>}{Enter}{/Shift}way?');
    expect(sent).toEqual([]);
    await keys.keyboard('{Enter}');
    expect(sent).toEqual([
      { headers: { 'Jig-Action-Key': KEY }, body: { words: 'why that\nway?', launch: 'launch-1', turn: 1 } },
    ]);
    expect(text.value).toBe('');
    expect(state()).toBe('On its way');
    expect(document.activeElement).toBe(text);
    await later();
    expect(document.activeElement).toBe(text);
    expect(await violations()).toEqual([]);
  });

  it('sends by the button, described by the words, and moves focus back to the box', async () => {
    open();
    const keys = user();
    const text = await field();
    await keys.type(text, 'go on then');
    await tabTo(keys, send);
    expect(send().getAttribute('aria-describedby')).toBe(text.id);
    await keys.keyboard(' ');
    expect(sent).toHaveLength(1);
    expect(document.activeElement).toBe(text);
  });

  it('keeps focus in the box when the conversation arrives after typing has started', async () => {
    let arrive = () => {};
    const held = new Promise<void>((resolve) => (arrive = resolve));
    const fetched = fetch;
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      if (url.endsWith(`/sessions/${BUILD}.json`)) await held;
      return fetched(url, init);
    });
    open();
    const keys = user();
    const text = await field();
    await keys.type(text, 'half');
    await act(async () => arrive());
    await later();
    expect(screen.queryByText('Reading the conversation…')).toBeNull();
    expect(document.activeElement).toBe(text);
  });

  it.each(['Control', 'Meta'])('still sends on %s+Enter', async (modifier) => {
    open();
    await user().type(await field(), `go on{${modifier}>}{Enter}{/${modifier}}`);
    expect(sent.map(({ body }) => body)).toMatchObject([{ words: 'go on' }]);
  });

  it.each([{ isComposing: true }, { keyCode: 229 }])(
    'leaves an Enter that belongs to an input method alone (%o)',
    async (composing) => {
      open();
      const text = await field();
      await user().type(text, 'にほん');
      expect(fireEvent.keyDown(text, { key: 'Enter', ...composing })).toBe(true);
      expect(sent).toEqual([]);
    },
  );

  it('sends nothing, and adds no line, when there are only spaces', async () => {
    open();
    const text = await field();
    await user().type(text, '   {Enter}');
    expect(sent).toEqual([]);
    expect(text.value).toBe('   ');
  });
});

describe('what became of the words', () => {
  it('shows them until the session has them, then says they were read', async () => {
    box = takes({ messages: [message('on its way')] });
    open();
    await field();
    expect(screen.getByText('why that way?')).toBeTruthy();
    expect(state()).toBe('On its way');
    expect(again()).toBeNull();
    box = takes();
    await later();
    expect(screen.queryByText('why that way?')).toBeNull();
    expect(state()).toBe('Read');
  });

  it('says words were read when the session had them before the next look', async () => {
    box = takes({ takes: 'interject' });
    answer = () => json({ ...box, messages: [message('on its way')] });
    open();
    const keys = user();
    const text = await field(/^Interject in /);
    await later();
    await keys.type(text, 'why that way?{Control>}{Enter}{/Control}');
    await later();
    expect(state()).toBe('Read');
    expect(screen.queryByRole('list', { name: 'Words sent' })).toBeNull();
  });

  const sentAt = (time: string, tail: string) => `${Date.parse(time).toString(16).padStart(12, '0')}-${tail}`;
  const heard = (time: string) => ({
    id: time,
    time,
    event: 'message',
    text: 'why that way?',
    author: 'developer',
  });
  const SENT = '2026-12-31T10:00:00Z';
  const copies = () =>
    within(screen.queryByRole('list', { name: 'Words sent' }) ?? document.createElement('ul')).queryAllByRole(
      'listitem',
    ).length;

  it.each([
    ['hides the copy once the conversation shows the words', 'on its way', ['2026-12-31T10:00:01Z'], 1, 0],
    ['keeps the copy when only an earlier message said the same', 'on its way', ['2026-12-31T09:59:00Z'], 1, 1],
    ['hides one copy for each time the words are shown', 'on its way', ['2026-12-31T10:00:01Z'], 2, 1],
    ['keeps words that were not read, though the conversation shows them', 'not read', ['2026-12-31T10:00:01Z'], 1, 1],
  ] as const)('%s', async (_, how, times, sends, left) => {
    said = times.map(heard);
    box = takes({
      messages: Array.from({ length: sends }, (_, n) => message(how, 'why that way?', sentAt(SENT, `${n}`))),
    });
    open();
    await field();
    await later();
    expect(screen.getAllByRole('article')).toHaveLength(times.length);
    expect(copies()).toBe(left);
    expect(state()).toBe(how === 'not read' ? 'Not read' : 'On its way');
  });

  it('keeps words that were not read, and sends them again only when asked', async () => {
    box = takes({ messages: [message('not read')] });
    answer = () => {
      box = takes({ messages: [message('on its way', 'why that way?', 'm2')] });
      return json(box);
    };
    open();
    const keys = user();
    const text = await field();
    await later();
    expect([state(), sent]).toEqual(['Not read', []]);
    await tabTo(keys, () => again()!);
    const described = again()!.getAttribute('aria-describedby')!;
    expect(document.getElementById(described)?.textContent).toBe('why that way?');
    expect(await violations()).toEqual([]);
    await keys.keyboard('{Enter}');
    expect(sent.map(({ body }) => body)).toEqual([
      { words: 'why that way?', launch: 'launch-1', turn: 1, replaces: 'm1' },
    ]);
    expect(again()).toBeNull();
    expect(document.activeElement).toBe(text);
  });

  it('says why a send was refused, keeping the words in the box', async () => {
    answer = () => new Response(`${MOVED}\n`, { status: 409 });
    open();
    const keys = user();
    const text = await field();
    await keys.type(text, 'yes{Control>}{Enter}{/Control}');
    await vi.waitFor(() => expect(state()).toBe(MOVED));
    expect(text.value).toBe('yes');
    box = takes({ question: { launch: 'launch-1', turn: 2 } });
    await later();
    await keys.type(text, '{Control>}{Enter}{/Control}');
    expect(sent.at(-1)!.body).toMatchObject({ turn: 2 });
  });

  it('keeps unsent words over a reload', async () => {
    const first = open();
    await user().type(await field(), 'half a thought');
    first.unmount();
    open();
    expect((await field()).value).toBe('half a thought');
  });
});

describe('where the box is', () => {
  it('asks to interject while the session is working', async () => {
    box = takes({ takes: 'interject' });
    open();
    expect((await field(/^Interject in /)).value).toBe('');
  });

  it('links an earlier session to the current one instead', async () => {
    open(GRILL);
    const link = await screen.findByRole('link', { name: 'Answer in the current session' });
    expect(screen.queryByRole('textbox')).toBeNull();
    await user().click(link);
    expect(location.pathname).toBe(`${HOME}runs/42/sessions/${BUILD}`);
    expect(await field()).toBeTruthy();
  });

  it('gives no box when the run takes no words, and says why and what to run', async () => {
    box = takes({
      takes: 'no',
      question: null,
      session: null,
      why: 'this stage of 42 runs in a terminal',
      command: 'jig implement 42',
    });
    open(GRILL);
    expect(await screen.findByText(/this stage of 42 runs in a terminal/)).toBeTruthy();
    expect(screen.getByText('jig implement 42')).toBeTruthy();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(await violations()).toEqual([]);
  });
});

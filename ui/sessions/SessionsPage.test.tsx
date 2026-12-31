import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SavedEvent } from '../conversation/events';
import { run, runs, saved as session, ticketStatus } from '../runs/sample';
import { EVERY } from '../runs/useSaved';
import { App } from '../shell/App';

const HOME = '/p/sample-app/';
const BUILD = 'runs/42/sessions/019b0000-build-id';

const said = (id: string, text: string): SavedEvent => ({
  id,
  time: '2026-12-28T10:00:00Z',
  event: 'message',
  text,
  author: 'agent',
});

const thread = [
  session('019b0000-grill-id', { phases: ['grill', 'plan'], host: 'claude', model: 'opus', folder: '/w/42', context: 182_400 }),
  session('019b0000-build-id', { phases: ['build'] }),
  session('019b0000-review-i', { phases: ['review'], state: 'waiting' }),
  session('agent-explore1', { parent: '019b0000-grill-id' }),
  session('agent-worker12', { parent: '019b0000-build-id' }),
  session('agent-nested12', { parent: 'agent-worker12' }),
];

let saved: Record<string, object | string>;
let asked: string[];

beforeEach(() => {
  asked = [];
  Element.prototype.scrollIntoView = () => {};
  saved = {
    'runs.json': {
      runs: [
        run('42', {
          title: 'Fix the login form',
          state: 'waiting',
          checkpoint: { phase: 'deploy' },
          sessions: { working: 0, waiting: 1 },
        }),
        run('41', { title: 'Show the basket total', state: 'finished', finished: '2026-12-20' }),
        run('checkout', { kind: 'spec', state: 'finished' }),
      ],
    },
    'runs/42/status.json': ticketStatus(),
    'runs/42/sessions.json': { sessions: thread },
    'runs/41/sessions.json': {
      sessions: [session('first-of-41', { phases: ['grill'] }), session('last-of-41', { phases: ['retro'] })],
    },
    'runs/41/sessions/first-of-41.json': { session: 'first-of-41', after: null, events: [] },
    'runs/checkout/sessions.json': { sessions: [] },
  };
  for (const { session: id } of thread)
    saved[`runs/42/sessions/${id}.json`] = { session: id, after: null, events: [said(`${id}:0`, `hello from ${id}`)] };
  vi.stubGlobal('fetch', async (url: string) => {
    const path = url.slice(HOME.length);
    asked.push(path);
    const answer = saved[path] ?? 'nothing saved there';
    return typeof answer === 'string'
      ? new Response(answer, { status: 404 })
      : new Response(JSON.stringify(answer), { status: 200 });
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const open = (path = '') => {
  history.replaceState(null, '', HOME + path);
  return render(<App />);
};
const timed = () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  return userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
};
const reads = (times: number) => act(() => vi.advanceTimersByTimeAsync(times * EVERY + 10));
const readsOf = (run: string) => asked.filter((path) => path === `runs/${run}/sessions.json`).length;

const list = () => within(screen.getByRole('region', { name: 'Session list' }));
const row = (name: RegExp) => list().findByRole('button', { name });
const titleOf = (element: Element) => element.textContent!.split(/[◆●✓?▶]/)[0];
const rows = () => list().getAllByRole('button', { name: /Level \d/ }).map(titleOf);
const facts = () => {
  const pane = screen.getByRole('complementary', { name: 'Session details' });
  const pairs = [...pane.querySelectorAll('dl > div')].map((pair) => [
    pair.querySelector('dt')!.textContent,
    pair.querySelector('dd')!.textContent,
  ]);
  return Object.fromEntries(pairs) as Record<string, string>;
};
const conversation = (name: string) => screen.findByRole('region', { name: `Conversation of ${name}` });
const holdsFocus = (shown: Element) => waitFor(() => expect(shown.contains(document.activeElement)).toBe(true));
const violations = async () => {
  const found = await axe.run(document.body, { rules: { 'color-contrast': { enabled: false } } });
  return found.violations.map(({ id, nodes }) => `${id}: ${nodes[0].html}`);
};
const narrow = () => {
  const usual = window.matchMedia;
  vi.stubGlobal('matchMedia', (query: string) => ({ ...usual(query), matches: query.includes('max-width') }));
  return () => vi.stubGlobal('matchMedia', usual);
};

describe('the session list', () => {
  it('has each run in the order given, its later sessions in one flat thread, with their step and state', async () => {
    open();
    await row(/^Build · build-id/);
    expect(rows()).toEqual([
      '42 Fix the login form',
      'Build · build-id',
      'Review · review-i',
      '41 Show the basket total',
      'checkout',
    ]);
    expect((await row(/^42/)).textContent).toMatch(/Waiting.*Needs your yes to start the deploy phase/);
    expect((await row(/^42/)).textContent).toContain('Grill, plan · grill-id');
    expect((await row(/^Build/)).textContent).toContain('Finished');
    expect((await row(/^Review/)).textContent).toContain('Waiting');
    const later = list().getByRole('list', { name: 'Later sessions of 42 Fix the login form' });
    expect(within(later).getAllByRole('button', { name: /Level 2/ }).length).toBe(2);
  });

  it('keeps the agents of a session under it, closed until asked for', async () => {
    open();
    await row(/^Build/);
    const user = userEvent.setup();
    await user.click(await row(/Show 1 agent under Build/));
    expect(rows()).toContain('Agent · worker12');
    expect(rows()).not.toContain('Agent · nested12');
    await user.click(await row(/Show 1 agent under 42/));
    expect(rows()).toContain('Agent · explore1');
  });

  it('reads a finished run only when it is opened, and once, and stops reading a closed one', async () => {
    const user = timed();
    open();
    await row(/^Build/);
    expect(readsOf('41')).toBe(0);
    await user.click(await row(/Show sessions under 41/));
    await row(/^Retro/);
    await reads(3);
    expect(readsOf('41')).toBe(1);
    expect(readsOf('42')).toBeGreaterThan(2);
    await user.click(await row(/Hide sessions under 42/));
    const before = readsOf('42');
    await reads(3);
    expect(readsOf('42')).toBe(before);
  });

  it('opens a closed run when a session in it starts waiting', async () => {
    const user = timed();
    saved['runs.json'] = { runs: [run('42', { sessions: { working: 1, waiting: 0 } })] };
    open();
    await row(/^Build/);
    await user.click(await row(/Hide sessions under 42/));
    expect(rows()).toEqual(['42']);
    saved['runs.json'] = { runs: [run('42', { sessions: { working: 0, waiting: 1 } })] };
    await reads(1);
    expect((await row(/^42/)).textContent).toContain('1 waiting');
    expect(rows().length).toBeGreaterThan(1);
  });

  it('opens the first session of a run from its own row, reading a closed run first', async () => {
    open();
    await userEvent.setup().click(await row(/^41/));
    await waitFor(() => expect(location.pathname).toBe(`${HOME}runs/41/sessions/first-of-41`));
    expect((await row(/^41/)).getAttribute('aria-current')).toBe('true');
    await waitFor(() => expect(facts().Phase).toBe('Grill'));
  });

  it('opens the run clicked last when an earlier one answers first, and none once it is closed', async () => {
    const answers: Record<string, () => void> = {};
    const answering = fetch;
    vi.stubGlobal('fetch', async (url: string) => {
      const held = /runs\/(4[01])\/sessions\.json$/.exec(url);
      if (held) await new Promise<void>((done) => (answers[held[1]] = done));
      return answering(url);
    });
    const of = (name: string) => ({ sessions: [session(`first-of-${name}`, { phases: ['grill'] })] });
    saved['runs.json'] = { runs: ['41', '40'].map((name) => run(name, { state: 'finished' })) };
    saved['runs/40/sessions.json'] = of('40');
    open();
    const user = userEvent.setup();
    await user.click(await row(/^41/));
    await user.click(await row(/^40/));
    await act(async () => answers['41']());
    await row(/Hide sessions under 41/);
    expect(location.pathname).toBe(HOME);
    await user.click(await row(/Hide sessions under 40/));
    await act(async () => answers['40']?.());
    expect(location.pathname).toBe(HOME);
    await user.click(await row(/^40/));
    await act(async () => answers['40']());
    await waitFor(() => expect(location.pathname).toBe(`${HOME}runs/40/sessions/first-of-40`));
  });

  it('says it is reading, and that there is nothing', async () => {
    saved['runs.json'] = { runs: [] };
    open();
    expect(screen.getByText('Reading the runs…')).toBeTruthy();
    expect(await screen.findByText('No sessions yet.')).toBeTruthy();
  });

  it('says why the runs, one run, or its sessions cannot be read', async () => {
    delete saved['runs.json'];
    const first = open();
    expect((await screen.findByRole('alert')).textContent).toBe("The runs can't be listed. nothing saved there");
    first.unmount();
    delete saved['runs/42/sessions.json'];
    saved['runs.json'] = { runs };
    open();
    expect((await screen.findAllByText("The sessions can't be shown. nothing saved there")).length).toBeGreaterThan(0);
    expect(list().getByText(/cut-implement.json is not valid JSON/)).toBeTruthy();
  });
});

describe('a chosen session', () => {
  it('opens its conversation beside the list, and follows it', async () => {
    const user = timed();
    open();
    await user.click(await row(/^Build/));
    expect(location.pathname).toBe(HOME + BUILD);
    const shown = await conversation('Build · build-id');
    await waitFor(() => expect(shown.textContent).toContain('hello from 019b0000-build-id'));
    await holdsFocus(shown);
    expect((await row(/^Build/)).getAttribute('aria-current')).toBe('true');
    saved[`${BUILD}/after/019b0000-build-id%3A0.json`] = {
      session: '019b0000-build-id',
      after: '019b0000-build-id:0',
      events: [said('new', 'something new')],
    };
    await reads(1);
    expect(shown.textContent).toContain('something new');
  });

  it('has its details beside it, and says what was not recorded', async () => {
    open('runs/42/sessions/019b0000-grill-id');
    await waitFor(() => expect(facts().Model).toBe('opus'));
    expect(facts()).toEqual({
      Run: '42 Fix the login form',
      Phase: 'Grill, plan',
      State: '✓Finished',
      Host: 'claude',
      Model: 'opus',
      Worktree: '/w/42',
      'Context size': '182k tokens',
      Session: '019b0000-grill-id',
    });
    const user = userEvent.setup();
    await user.click(await row(/Show 1 agent under Build/));
    await user.click(await row(/^Agent · worker12/));
    await waitFor(() => expect(facts().Session).toBe('agent-worker12'));
    for (const name of ['Phase', 'Host', 'Model', 'Worktree', 'Context size'])
      expect(facts()[name]).toBe('not recorded');
  });

  it('opens here when chosen on the page of its run, which it links back to', async () => {
    open('runs/42');
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: /^019b0000-build-id/ }));
    expect(await conversation('Build · build-id')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Sessions' }).getAttribute('aria-current')).toBe('true');
    expect((await row(/^Build/)).getAttribute('aria-current')).toBe('true');
    await user.click(screen.getByRole('link', { name: '42 Fix the login form' }));
    expect(location.pathname).toBe(`${HOME}runs/42`);
    expect(screen.queryByRole('region', { name: /^Conversation/ })).toBeNull();
  });

  it('is still chosen after a reload, with its finished run and its branch open', async () => {
    saved['runs.json'] = { runs: [run('42', { state: 'finished' })] };
    const nested = async () => {
      expect((await row(/^Agent · nested12/)).getAttribute('aria-current')).toBe('true');
      expect(await conversation('Agent · nested12')).toBeTruthy();
    };
    const first = open('runs/42/sessions/agent-nested12');
    await nested();
    first.unmount();
    render(<App />);
    await nested();
  });

  it('says so when it is not in its run', async () => {
    open('runs/42/sessions/gone');
    expect(await screen.findByText(/The conversation can't be shown/)).toBeTruthy();
    expect(await screen.findByText('Run 42 has no such session.')).toBeTruthy();
  });

  it('says so when its run is not there', async () => {
    open('runs/none/sessions/gone');
    expect(await screen.findByText('There is no run none.')).toBeTruthy();
  });
});

describe('on a narrow page', () => {
  let widen: () => void;
  beforeEach(() => {
    widen = narrow();
  });
  afterEach(() => widen());

  it('leaves the list for the conversation, and brings it back by its button', async () => {
    open();
    const user = userEvent.setup();
    await user.click(await row(/^Build/));
    expect(screen.queryByRole('region', { name: 'Session list' })).toBeNull();
    await holdsFocus(await conversation('Build · build-id'));
    await user.click(screen.getByRole('button', { name: 'Show session list' }));
    expect((await row(/^Build/)).getAttribute('aria-current')).toBe('true');
    await user.click(await row(/^Build/));
    expect(screen.queryByRole('region', { name: 'Session list' })).toBeNull();
    expect(document.activeElement).not.toBe(document.body);
  });

  const listed = () => screen.queryByRole('region', { name: 'Session list' });

  it('shows the list again on Back and from the header', async () => {
    open(BUILD);
    const user = userEvent.setup();
    await user.click(screen.getByRole('link', { name: 'Sessions' }));
    expect(listed()).toBeTruthy();
    await user.click(await row(/^Build/));
    expect(listed()).toBeNull();
    history.replaceState(null, '', HOME);
    act(() => void dispatchEvent(new PopStateEvent('popstate')));
    expect(listed()).toBeTruthy();
    expect(await violations()).toEqual([]);
  });

  it('shows only the conversation when it is opened from the page of its run', async () => {
    open('runs/42');
    await userEvent.setup().click(await screen.findByRole('button', { name: /^019b0000-build-id/ }));
    expect(await conversation('Build · build-id')).toBeTruthy();
    expect(listed()).toBeNull();
    expect(await violations()).toEqual([]);
  });

  it('starts at the conversation when its address names one', async () => {
    open(BUILD);
    expect(await conversation('Build · build-id')).toBeTruthy();
    expect(screen.queryByRole('region', { name: 'Session list' })).toBeNull();
  });
});

describe('by keyboard and screen reader', () => {
  it('is walked from the list into a conversation', async () => {
    open();
    await row(/^Build/);
    const user = userEvent.setup();
    screen.getByRole('button', { name: 'Hide details' }).focus();
    const reached: string[] = [];
    while (!/^Build/.test(document.activeElement!.textContent!) && reached.length < 9) {
      await user.tab();
      reached.push(titleOf(document.activeElement!).replace(/^[▸▾] |[ ,]+$/g, ''));
    }
    expect(reached).toEqual([
      '42 Fix the login form',
      'Hide sessions under 42 Fix the login form',
      'Show 1 agent under 42 Fix the login form',
      'Build · build-id',
    ]);
    await user.keyboard('{Enter}');
    await holdsFocus(await conversation('Build · build-id'));
  });

  it.each(['', BUILD, 'runs/42/sessions/gone'])('has no violations at "%s"', async (path) => {
    open(path);
    await row(/^Build/);
    await waitFor(() => expect(screen.queryAllByText(/^Reading/)).toEqual([]));
    expect(await violations()).toEqual([]);
  });
});

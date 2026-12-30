import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../shell/App';
import { RUN_STATES } from '../shell/labels';
import type { Run } from './runs';
import { run, runs, saved as savedSession, sessionList, specStatus, ticketStatus } from './sample';
import { EVERY } from './useSaved';

const HOME = '/p/sample-app/';

let saved: Record<string, object | string>;

const serve = (all: Run[] = runs) => {
  saved = {
    'runs.json': { runs: all },
    'runs/42/status.json': ticketStatus(),
    'runs/42/sessions.json': { sessions: sessionList },
    'runs/search/status.json': specStatus,
    'runs/search/sessions.json': { sessions: [] },
    'runs/42/sessions/helper.json': { session: 'helper', events: [] },
    'runs/cut/status.json': '/runs/cut-implement.json is not valid JSON',
  };
  const fetched = vi.fn(async (url: string) => {
    const answer = saved[url.slice(HOME.length)] ?? 'no such run';
    return typeof answer === 'string'
      ? new Response(answer, { status: 404 })
      : new Response(JSON.stringify(answer), { status: 200 });
  });
  vi.stubGlobal('fetch', fetched);
  return fetched;
};

const open = (path: string) => {
  history.replaceState(null, '', HOME + path);
  return render(<App />);
};

const list = () => screen.findByRole('list', { name: 'Runs' });
const names = async () =>
  within(await list())
    .getAllByRole('link')
    .map((link) => link.textContent!.split(' ')[0]);
const row = async (name: RegExp) => (await screen.findByRole('link', { name })).closest('li')!.textContent!;
const nextRead = () => act(() => vi.advanceTimersByTimeAsync(EVERY + 10));

const violations = async () => {
  const found = await axe.run(document.body, { rules: { 'color-contrast': { enabled: false } } });
  return found.violations.map(({ id, nodes }) => `${id}: ${nodes[0].html}`);
};

beforeEach(() => void serve());
afterEach(() => void vi.useRealTimers());

describe('run list', () => {
  it('names the state of every run of both kinds, and what a waiting one needs', async () => {
    open('runs');
    expect(await names()).toEqual(runs.map((each) => each.run));
    for (const each of runs) {
      const name = RUN_STATES.find(({ id }) => id === each.state)!.name;
      const shown = await row(new RegExp(`^${each.run}\\b`));
      expect(shown).toContain(name);
      expect(shown).toContain(each.kind === 'spec' ? 'Spec run' : 'Ticket run');
    }
    expect(await row(/^42/)).toContain('Needs your yes to start the build phase');
    expect(await row(/^search/)).toContain('Needs your yes to merge ticket 7');
    expect(await row(/^checkout/)).toContain('2 of 5 tickets merged');
  });

  it('says how many sessions of each run are working and waiting', async () => {
    open('runs');
    expect(await row(/^42/)).toContain('Sessions: 2 working, 1 waiting');
    expect(await row(/^checkout/)).toContain('Sessions: 3 working, 0 waiting');
    expect(await row(/^45/)).toContain('sessions not known');
    expect(screen.getByText(/some of a stage in progress can be missing/)).toBeTruthy();
  });

  it('says why a run cannot be read, and what was not recorded', async () => {
    open('runs');
    expect(await row(/^cut/)).toContain("Can't be read in full: /runs/cut-implement.json is not valid JSON");
    expect(await row(/^45/)).toContain('No date recorded');
  });

  it('calls a state it does not know unknown', async () => {
    serve([run('9', { state: 'paused' })]);
    open('runs');
    expect(await row(/^9/)).toContain('Unknown');
  });

  it('is searched and filtered by kind, state and date, and says how many are left out', async () => {
    open('runs');
    const user = userEvent.setup();
    await list();
    await user.type(screen.getByRole('searchbox', { name: 'Search' }), 'LOGIN fix');
    expect(await names()).toEqual(['42']);
    await user.click(screen.getByRole('button', { name: 'Clear filters' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Kind' }), 'Spec run');
    await user.selectOptions(screen.getByRole('combobox', { name: 'State' }), 'Waiting');
    expect(await names()).toEqual(['search']);
    expect(location.search).toBe('?kind=spec&state=waiting');
    await user.click(screen.getByRole('button', { name: 'Clear filters' }));
    await user.type(screen.getByLabelText('From'), '2026-12-21');
    await user.type(screen.getByLabelText('To'), '2026-12-24');
    expect(await names()).toEqual(['42', '43', 'checkout']);
    expect(screen.getByRole('status').textContent).toBe('3 of 10 runs shown. 4 more with no date recorded.');
  });

  it('keeps its filters over a reload, and ignores ones it does not know', async () => {
    const { unmount } = open('runs?state=waiting&kind=spec');
    expect(await names()).toEqual(['search']);
    unmount();
    render(<App />);
    expect(await names()).toEqual(['search']);
    unmount();
    document.body.replaceChildren();
    open('runs?state=nope&from=soon');
    expect((await names()).length).toBe(runs.length);
  });

  it('says so when there are no runs, and when none can be listed', async () => {
    serve([]);
    const { unmount } = open('runs');
    expect(await screen.findByText(/No runs yet/)).toBeTruthy();
    unmount();
    saved = { 'runs.json': 'no settings at /shop' };
    open('runs');
    expect((await screen.findByRole('alert')).textContent).toBe('no settings at /shop');
  });
});

describe('dashboard', () => {
  it('names each state with its count, an empty one too, and opens a run by keyboard', async () => {
    serve(runs.filter(({ state }) => state !== 'ready'));
    open('runs');
    const user = userEvent.setup();
    await list();
    screen.getByRole('radio', { name: 'As a list' }).focus();
    await user.keyboard('{ArrowRight}');
    const headings = screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent);
    expect(headings).toEqual(['Waiting (2)', 'In session (2)', 'Ready (0)', 'Unknown (3)', 'Finished (2)']);
    expect(screen.getByRole('region', { name: 'Ready (0)' }).textContent).toContain('No runs.');
    expect(await violations()).toEqual([]);
    await user.tab();
    expect(document.activeElement!.textContent).toBe('42 Fix the login form');
    await user.keyboard('{Enter}');
    expect(document.activeElement).toBe(screen.getByRole('heading', { level: 1, name: 'Run 42' }));
    history.back();
    await waitFor(() => expect(document.activeElement!.textContent).toBe('42 Fix the login form'));
    expect(screen.getByRole('region', { name: 'Waiting (2)' })).toBeTruthy();
  });
});

const facts = async (section: string) => {
  const region = await screen.findByRole('region', { name: section });
  const value = (term: HTMLElement) => term.nextElementSibling!.textContent!;
  return Object.fromEntries(within(region).getAllByRole('term').map((term) => [term.textContent!, value(term)]));
};
const lines = (section: string) =>
  within(screen.getByRole('region', { name: section }))
    .getAllByRole('listitem')
    .map((line) => line.textContent);

describe('run page', () => {
  it('shows every field `jig status` reports for a ticket run', async () => {
    open('runs/42');
    expect(await facts('Status')).toEqual({
      Kind: 'Ticket run',
      Phase: 'plan (stage A)',
      Host: 'claude',
      'Next host': 'codex',
      Finished: 'not finished',
      Branch: 'work/42',
      Worktree: '/work/42',
      'Autonomy level': '1',
      'Start commit': 'aaa111',
      'End commit': 'not recorded',
    });
    expect(await facts('Workflow settings')).toEqual({
      'checks.command': './check.sh',
      'checks.slow': '[]',
      implementers: '2',
    });
    expect(await facts('Records')).toEqual({ Handoff: '/runs/42-handoff.md', 'Friction log': '/runs/42.md' });
    expect(lines('Phases')).toEqual(['grill: done', 'plan: current', 'build: pending']);
    expect(lines('Next')).toEqual(['start session: plan phase']);
    expect(lines('Checkpoints that need your yes')).toEqual(['plan']);
    expect(document.title).toBe('Run 42 · sample-app · jig');
  });

  it('shows every field `jig status` reports for a spec run, and says what was not recorded', async () => {
    open('runs/search');
    expect(await facts('Status')).toEqual({
      Kind: 'Spec run',
      Branch: 'integration/search',
      Worktree: 'not recorded',
      'Autonomy level': '0',
      'Start commit': 'not recorded',
      'End commit': 'not recorded',
    });
    expect(await facts('Workflow settings')).toEqual({ Settings: 'not recorded' });
    expect(Object.values(await facts('Records'))).toEqual(Object.values(specStatus.records));
    const [first, second] = lines('Tickets');
    for (const part of ['6 Index the shop', 'blocked', 'needs a decision', 'work/6', '/work/6'])
      expect(first).toContain(part);
    for (const part of ['7 Search box', 'pending', 'Behind a blocked ticket', '5, 6', 'Waiting for6', 'not recorded'])
      expect(second).toContain(part);
    expect(lines('Steps')).toEqual([
      'explore (step 2: exploration): skipped, small',
      'tickets (step 4-6: every ticket): pending',
    ]);
    expect(lines('Notes')).toEqual(['open: Ask about <b>synonyms</b>']);
    expect(lines('Next')).toEqual(['merge: ticket 7']);
    expect(lines('Checkpoints that need your yes')).toEqual(['merge, ticket 7']);
  });

  it('says why a run cannot be read', async () => {
    open('runs/cut');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe("This run can't be shown. /runs/cut-implement.json is not valid JSON");
  });
});

const sessionRow = (id: string) => screen.findByRole('button', { name: new RegExp(`^${id}\\b`) });
const inGroup = (name: string) =>
  within(screen.getByRole('region', { name }))
    .getAllByRole('button', { name: /Level/ })
    .map((each) => each.textContent!.split(/[◆●✓]/)[0]);

describe('sessions on a run page', () => {
  it('groups them by the phase of the session at the top of each tree', async () => {
    open('runs/42');
    await sessionRow('grill');
    expect(inGroup('grill')).toEqual(['grill']);
    expect(inGroup('build')).toEqual(['build', 'helper', 'explore']);
    expect(inGroup('Phase not recorded')).toEqual(['stray']);
  });

  it('shows what was recorded of each, and says what was not', async () => {
    open('runs/42');
    const full = (await sessionRow('grill')).textContent;
    for (const part of ['Finished', 'Phase: grill, plan', 'Host: claude', 'Model: opus', 'Worktree: /work/42'])
      expect(full).toContain(part);
    expect(full).toContain('Context: 182k tokens');
    const empty = (await sessionRow('stray')).textContent;
    for (const part of ['Phase', 'Host', 'Model', 'Worktree', 'Context']) expect(empty).toContain(`${part}: not recorded`);
  });

  it('opens a session at its own address, keeping the run, with focus on its conversation, over a reload', async () => {
    const { unmount } = open('runs/42');
    const row = await sessionRow('helper');
    await userEvent.setup().click(row);
    expect(location.pathname).toBe(`${HOME}runs/42/sessions/helper`);
    expect(row.getAttribute('aria-current')).toBe('true');
    const heading = await screen.findByRole('heading', { name: 'Conversation of helper' });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    unmount();
    render(<App />);
    expect((await sessionRow('helper')).getAttribute('aria-current')).toBe('true');
    expect(screen.getByRole('heading', { level: 1, name: 'Run 42' })).toBeTruthy();
  });

  it('opens a closed branch when a session three deep starts waiting, leaving focus where it was', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    open('runs/42');
    await sessionRow('grill');
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(screen.getByRole('button', { name: /sessions under build/ }));
    const back = screen.getByRole('link', { name: 'All runs' });
    back.focus();
    saved['runs/42/sessions.json'] = {
      sessions: sessionList.map((each) =>
        each.session === 'explore' ? savedSession('explore', { parent: 'helper', state: 'waiting' }) : each,
      ),
    };
    await nextRead();
    expect((await sessionRow('explore')).textContent).toContain('Waiting');
    expect(document.activeElement).toBe(back);
  });

  it('has no accessibility violations with a branch closed', async () => {
    open('runs/42');
    await sessionRow('grill');
    await userEvent.setup().click(screen.getByRole('button', { name: /sessions under build/ }));
    expect(await violations()).toEqual([]);
  });

  it('says why the sessions cannot be read, and that a run has none', async () => {
    const { unmount } = open('runs/search');
    expect(await screen.findByText('No sessions yet.')).toBeTruthy();
    unmount();
    delete saved['runs/42/sessions.json'];
    open('runs/42');
    expect(await screen.findByText(/The sessions can't be shown\. no such run/)).toBeTruthy();
  });
});

describe('while the page is open', () => {
  beforeEach(() => void vi.useFakeTimers({ shouldAdvanceTime: true }));

  it('changes the list when a run moves on', async () => {
    open('runs');
    expect(await row(/^43/)).toContain('Ready');
    saved['runs.json'] = { runs: [run('43', { state: 'finished', finished: '2026-12-28' })] };
    await nextRead();
    expect(await row(/^43/)).toContain('Finished');
  });

  it('keeps focus on a run that moves to another group, and takes none once focus has left it', async () => {
    open('runs?view=state');
    const focused = await screen.findByRole('link', { name: /^43/ });
    const move = async (state: string) => {
      saved['runs.json'] = { runs: [run('43', { state })] };
      await nextRead();
    };
    focused.focus();
    await move('finished');
    const finished = screen.getByRole('region', { name: 'Finished (1)' });
    expect(document.activeElement).toBe(within(finished).getByRole('link', { name: '43' }));
    (document.activeElement as HTMLElement).blur();
    await move('ready');
    expect(document.activeElement).toBe(document.body);
  });

  it('changes an open run, keeping focus where it was', async () => {
    saved['runs/42/sessions.json'] = { sessions: [] };
    open('runs/42');
    expect((await facts('Status')).Phase).toBe('plan (stage A)');
    const back = screen.getByRole('link', { name: 'All runs' });
    back.focus();
    saved['runs/42/status.json'] = ticketStatus({ phase: 'build', stage: 'B' });
    saved['runs.json'] = { runs: [run('42', { title: 'Fix the login form' })] };
    await nextRead();
    expect((await facts('Status')).Phase).toBe('build (stage B)');
    expect(within(screen.getByRole('main')).getByText('In session')).toBeTruthy();
    expect(document.activeElement).toBe(back);
  });

  it('keeps what it last read when jig ui stops, says so, and catches up', async () => {
    open('runs/42');
    await facts('Status');
    const answering = fetch;
    vi.stubGlobal('fetch', async () => Promise.reject(new TypeError('gone')));
    await nextRead();
    expect(screen.getByRole('alert').textContent).toMatch(/Showing what was last read.*isn't answering/);
    expect((await facts('Status')).Phase).toBe('plan (stage A)');
    vi.stubGlobal('fetch', answering);
    await nextRead();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('only ever reads the list and the open run, and stops when the page is left', async () => {
    const fetched = serve();
    const { unmount } = open('runs/42');
    await facts('Status');
    await nextRead();
    unmount();
    const asked = fetched.mock.calls.length;
    await vi.advanceTimersByTimeAsync(3 * EVERY);
    expect(fetched.mock.calls.length).toBe(asked);
    const addresses = new Set(fetched.mock.calls.map((call) => call.join()));
    expect(addresses).toEqual(new Set(['runs.json', 'runs/42/status.json', 'runs/42/sessions.json', 'runs/42/action.json'].map((at) => HOME + at)));
  });
});

describe('by keyboard and screen reader', () => {
  it('is walked from the filters to a run and back to its row', async () => {
    open('runs?kind=ticket');
    await list();
    const user = userEvent.setup();
    screen.getByRole('searchbox', { name: 'Search' }).focus();
    const reached: string[] = [];
    while (!/^42/.test(document.activeElement!.textContent!) && reached.length < 20) {
      await user.tab();
      const at = document.activeElement as HTMLInputElement;
      reached.push(at.labels?.[0]?.textContent || at.textContent!);
    }
    expect(reached).toEqual([
      'Kind',
      'State',
      'From',
      'To',
      'As a list',
      'Clear filters',
      '41 Show the basket total',
      '42 Fix the login form',
    ]);
    await user.keyboard('{Enter}');
    expect(location.pathname).toBe(`${HOME}runs/42`);
    expect(document.activeElement).toBe(screen.getByRole('heading', { level: 1, name: 'Run 42' }));
    await user.tab();
    expect(document.activeElement!.textContent).toBe('All runs');
    await user.keyboard('{Enter}');
    expect(location.pathname + location.search).toBe(`${HOME}runs?kind=ticket`);
    expect(document.activeElement!.textContent).toBe('42 Fix the login form');
  });

  it.each(['runs', 'runs/42', 'runs/search', 'runs/cut'])('has no accessibility violations at %s', async (path) => {
    open(path);
    await waitFor(() => expect(screen.queryByText(/^Reading/)).toBeNull());
    expect(await violations()).toEqual([]);
  });
});

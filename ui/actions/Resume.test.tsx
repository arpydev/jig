import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { run, ticketStatus } from '../runs/sample';
import { EVERY, STOPPED } from '../runs/useSaved';
import { App } from '../shell/App';

const HOME = '/p/sample-app/';
const KEY = '0123456789abcdef0123456789abcdef';
const REFUSAL = 'Run 42 is at its plan phase.\nRun it in a terminal: jig resume 42';

let action: object;
let answer: () => Promise<Response>;
let listed = run('42', { state: 'ready' });
let phase = 'plan';
let presses: RequestInit[];
let gone: boolean;

const json = (body: object) => new Response(JSON.stringify(body), { status: 200 });
const running = { state: 'running' };
const done = (ok: boolean, said: string) => ({ state: 'done', ok, said });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  action = { state: 'idle' };
  listed = run('42', { state: 'ready' });
  phase = 'plan';
  presses = [];
  gone = false;
  answer = async () => {
    action = running;
    return json(action);
  };
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') {
      expect(url).toBe(`${HOME}runs/42/resume`);
      presses.push(init);
      return answer();
    }
    if (gone) throw new TypeError('gone');
    const saved: Record<string, object> = {
      'runs.json': { runs: [listed] },
      'runs/42/status.json': ticketStatus({ phase }),
      'runs/42/sessions.json': { sessions: [] },
      'runs/42/action.json': action,
    };
    return json(saved[url.slice(HOME.length)]);
  });
});
afterEach(() => void vi.useRealTimers());

const open = (after = '') => {
  history.replaceState(null, '', `${HOME}runs/42${after}`);
  return render(<App />);
};
const user = () => userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
const button = () => screen.findByRole('button', { name: 'Resume run 42' });
const said = () => screen.getByRole('status', { name: 'Resume result' }).textContent;
const later = () => act(() => vi.advanceTimersByTimeAsync(EVERY + 10));
const off = async () => (await button()).getAttribute('aria-disabled') === 'true';

const violations = async () => {
  const found = await axe.run(document.body, { rules: { 'color-contrast': { enabled: false } } });
  return found.violations.map(({ id, nodes }) => `${id}: ${nodes[0].html}`);
};

const tabToResume = async (keys: ReturnType<typeof user>) => {
  const control = await button();
  for (let step = 0; step < 20 && document.activeElement !== control; step += 1) await keys.tab();
  expect(document.activeElement).toBe(control);
  return control;
};

describe('resume by keyboard', () => {
  it('is reached by tabbing, runs once, and says how it ended beside it, keeping focus', async () => {
    open(`#key=${KEY}`);
    const keys = user();
    const control = await tabToResume(keys);
    await keys.keyboard('{Enter}');
    expect(said()).toBe('Resuming run 42…');
    expect(presses).toEqual([{ method: 'POST', headers: { 'Jig-Action-Key': KEY } }]);
    expect(await off()).toBe(true);
    expect(document.activeElement).toBe(control);
    expect(await violations()).toEqual([]);
    action = done(true, 'The build stage ran.');
    await later();
    expect(said()).toBe('The build stage ran.');
    expect(await off()).toBe(false);
    expect(document.activeElement).toBe(control);
    expect(control.parentElement!.contains(screen.getByRole('status', { name: 'Resume result' }))).toBe(true);
  });

  it("shows the command's refusal word for word, keeping focus", async () => {
    open(`#key=${KEY}`);
    const keys = user();
    const control = await tabToResume(keys);
    answer = async () => json((action = done(false, REFUSAL)));
    await keys.keyboard(' ');
    expect(said()).toBe(REFUSAL);
    await later();
    expect(said()).toBe(REFUSAL);
    expect(document.activeElement).toBe(control);
    expect(await violations()).toEqual([]);
  });

  it.each([
    ['idle', { state: 'idle' }],
    ['an earlier result', done(true, 'The plan stage ran.')],
  ])("keeps the server's own refusal while the server still says %s", async (_, before) => {
    action = before;
    open();
    await later();
    answer = async () => new Response('An action needs the page `jig ui` opened.\n', { status: 403 });
    await user().click(await button());
    await later();
    await later();
    expect(said()).toBe('An action needs the page `jig ui` opened.');
    expect(await off()).toBe(false);
  });
});

describe('one press, one action', () => {
  it('ignores a second press before and after the first is answered', async () => {
    open();
    let reply!: (response: Response) => void;
    answer = () => new Promise((resolve) => (reply = resolve));
    const keys = user();
    const control = await button();
    await keys.dblClick(control);
    await later();
    expect(said()).toBe('Resuming run 42…');
    await act(async () => reply(json((action = running))));
    await keys.click(control);
    expect(presses.length).toBe(1);
  });

  it('shows an action still running after a reload, and sends nothing', async () => {
    action = running;
    const { unmount } = open();
    await later();
    unmount();
    render(<App />);
    await later();
    expect(said()).toBe('Resuming run 42…');
    await user().click(await button());
    expect(presses).toEqual([]);
  });

  it('stops saying the server is gone once it answers', async () => {
    open();
    answer = async () => {
      throw new TypeError('gone');
    };
    const control = await button();
    gone = true;
    await user().click(control);
    await later();
    expect(said()).toBe(STOPPED);
    gone = false;
    await later();
    await later();
    expect(said()).toBe('');
    expect(presses.length).toBe(1);
  });

  it('never sends again when the connection drops, and catches up', async () => {
    open();
    answer = async () => {
      action = running;
      throw new TypeError('gone');
    };
    const control = await button();
    action = { state: 'idle' };
    gone = true;
    await user().click(control);
    await later();
    expect(said()).toBe(STOPPED);
    gone = false;
    await later();
    await later();
    expect(said()).toBe('Resuming run 42…');
    expect(presses.length).toBe(1);
  });
});

describe('when the terminal acted first', () => {
  it('shows the refusal, then the state the terminal left', async () => {
    open();
    const control = await button();
    await screen.findByText('plan (stage A)');
    phase = 'build';
    answer = async () => json((action = done(false, 'Run 42 is still running.')));
    await user().click(control);
    expect(said()).toBe('Run 42 is still running.');
    await later();
    expect(screen.getByText('build (stage A)')).toBeTruthy();
    expect(said()).toBe('Run 42 is still running.');
    action = { state: 'idle' };
    await later();
    expect(said()).toBe('');
  });
});

describe('where it shows', () => {
  it.each(['ready', 'waiting', 'in-session', 'unknown'])('shows on a run that is %s', async (state) => {
    listed = run('42', { state });
    open();
    expect(await button()).toBeTruthy();
  });

  it('does not show on a finished run', async () => {
    listed = run('42', { state: 'finished' });
    open();
    await screen.findByRole('region', { name: 'Status' });
    expect(screen.queryByRole('button', { name: /^Resume/ })).toBeNull();
  });

  it('stays, with its result and focus, when the run finishes', async () => {
    open();
    const control = await button();
    await user().click(control);
    listed = run('42', { state: 'finished' });
    action = done(true, 'The run is finished.');
    await later();
    await later();
    expect(said()).toBe('The run is finished.');
    expect(document.activeElement).toBe(control);
  });
});

describe('the second key', () => {
  it('leaves the address and is kept for a reload', async () => {
    const { unmount } = open(`#key=${KEY}`);
    expect(location.hash).toBe('');
    unmount();
    open();
    await user().click(await button());
    expect(presses[0].headers).toEqual({ 'Jig-Action-Key': KEY });
  });
});

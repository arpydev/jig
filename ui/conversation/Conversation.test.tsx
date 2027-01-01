import { MantineProvider } from '@mantine/core';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../shell/App';
import { ticketStatus } from '../runs/sample';
import { Markdown } from './Markdown';
import { events } from './sample';

const HOME = '/p/sample-app/';
const SESSION = 'runs/42/sessions/s1';

let jumped: string[];

beforeEach(() => {
  jumped = [];
  Element.prototype.scrollIntoView = function () {
    jumped.push(this.id);
  };
  const saved: Record<string, object> = {
    'runs.json': { runs: [] },
    'runs/42/status.json': ticketStatus(),
    'runs/42/sessions.json': { sessions: [] },
    'runs/42/sessions/s1.json': { session: 's1', events },
  };
  vi.stubGlobal('fetch', async (url: string) => {
    const answer = saved[url.slice(HOME.length)];
    return answer
      ? new Response(JSON.stringify(answer), { status: 200 })
      : new Response('no session s9 in this run', { status: 404 });
  });
});

afterEach(() => void vi.restoreAllMocks());

const open = (path = SESSION) => {
  history.replaceState(null, '', HOME + path);
  return render(<App />);
};

const place = (tops: Record<string, number>) =>
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const top = this.tagName === 'MAIN' ? 0 : (tops[this.id] ?? 700);
    return { top, bottom: this.tagName === 'MAIN' ? 600 : top + 100 } as DOMRect;
  });

const conversation = async () => {
  const region = await screen.findByRole('region', { name: 'Conversation of s1' });
  await waitFor(() => expect(region.querySelector('article')).toBeTruthy());
  return region;
};
const call = async (name: RegExp) => within(await conversation()).getByRole('button', { name });
const opened = async (name: RegExp) => {
  const button = await call(name);
  await userEvent.click(button);
  return document.getElementById(button.getAttribute('aria-controls')!)!;
};

describe('a conversation', () => {
  it('shows messages as Markdown with their author, and highlights code', async () => {
    open();
    const shown = await conversation();
    expect(within(shown).getByRole('heading', { name: 'Plan', level: 4 })).toBeTruthy();
    expect(within(shown).getByRole('table')).toBeTruthy();
    expect(shown.textContent).toContain('Developer');
    expect(shown.textContent).toContain('Another session');
    expect(shown.textContent).toContain('Author not recorded');
    await waitFor(() => expect(shown.querySelector('pre span[style*="--shiki"]')).toBeTruthy());
    expect(shown.textContent).toContain('[image not saved]');
  });

  it('names each message by who said it, showing no name for mine or the agent\'s', async () => {
    open();
    const shown = await conversation();
    for (const [author, seen] of [['Developer', false], ['Agent', false], ['Another session', true]] as const) {
      const [message] = within(shown).getAllByRole('article', { name: new RegExp(`^${author} `) });
      expect(message.querySelector('h3')!.firstChild!.nodeType === Node.TEXT_NODE).toBe(seen);
    }
  });

  it('puts a message\'s headings under its author, without skipping a level', () => {
    render(<Markdown text={'### First\n\n# Top\n\n### Under\n\n#### Deeper\n\n##### Deepest\n\n> ## Quoted'} />);
    expect(screen.getAllByRole('heading').map((heading) => heading.tagName)).toEqual(['H4', 'H4', 'H5', 'H6', 'H6', 'H5']);
  });

  it('keeps a tool call closed, with its result inside', async () => {
    open();
    const button = await call(/Command: cargo test/);
    expect(button.getAttribute('aria-expanded')).toBe('false');
    expect((await conversation()).textContent).not.toContain('12 passed');
    expect((await opened(/Command: cargo test/)).textContent).toContain('12 passed');
    expect((await call(/Command: false.*failed/))).toBeTruthy();
    expect((await opened(/Command: sleep/)).textContent).toContain('No result saved.');
  });

  it('shows an edit as a diff with its file and line to copy', async () => {
    const user = userEvent.setup();
    open();
    await user.click(await call(/Edit: src\/app\.rs/));
    const diff = (await conversation()).querySelector('[data-diff]')!;
    expect([...diff.querySelectorAll('[data-line]')].map((line) => line.textContent)).toEqual([
      '  fn main() {',
      '- removed:     old();',
      '+ added:     new();',
      '  }',
    ]);
    await user.click(await call(/Copy src\/app\.rs:12/));
    expect(await navigator.clipboard.readText()).toBe('src/app.rs:12');
    expect((await conversation()).textContent).toContain('Copied');
    expect((await opened(/Edit: old\.rs/)).textContent).toContain('change not recorded');
  });

  it('cannot run or load anything from a session', async () => {
    open();
    await opened(/Command: cat page\.html/);
    const shown = await conversation();
    expect(shown.querySelector('script, img, iframe, object, embed, video, audio, source, form, style, link')).toBeNull();
    expect(shown.querySelector('[onerror], [onload], [onclick], a[href^="javascript:"]')).toBeNull();
    expect(shown.textContent).toContain('<script>steal()</script>');
    const remote = within(shown).getByRole('link', { name: /a tracker/ });
    expect([remote.getAttribute('href'), remote.getAttribute('target')]).toEqual(['https://example.com/x.png', '_blank']);
  });

  it('opens at the message its address names, and keeps it there on reload', async () => {
    const first = open(`${SESSION}#m3:0`);
    await conversation();
    await waitFor(() => expect(jumped).toEqual(['m3:0']));
    expect(document.activeElement!.id).toBe('m3:0');
    first.unmount();
    render(<App />);
    await conversation();
    await waitFor(() => expect(jumped).toEqual(['m3:0', 'm3:0']));
    expect(location.pathname + location.hash).toBe(`${HOME}${SESSION}#m3:0`);
  });

  it('moves the address as messages scroll past', async () => {
    open();
    await conversation();
    place({ 'm1:0': -900, 'm2:0': -300, 'm3:0': 20 });
    document.dispatchEvent(new Event('scroll'));
    await waitFor(() => expect(location.hash).toBe('#m3:0'));
  });

  it('opens at the newest message after a skip to the content', async () => {
    open(`${SESSION}#content`);
    await conversation();
    await waitFor(() => expect(document.activeElement!.id).toBe('m4:0'));
    expect(jumped).not.toContain('content');
    expect(screen.queryByText('No message at this address.')).toBeNull();
  });

  it('names the first message above it, so a reload starts at the top', async () => {
    open(`${SESSION}#m3:0`);
    await conversation();
    place({});
    document.dispatchEvent(new Event('scroll'));
    await waitFor(() => expect(location.hash).toBe('#m1:0'));
  });

  it('opens at the newest message, and drops the address there, so a reload does too', async () => {
    const mark = vi.fn();
    Element.prototype.scrollIntoView = function (how) {
      mark(this.previousElementSibling?.textContent, how);
    };
    open();
    const region = await conversation();
    await waitFor(() => expect(mark).toHaveBeenLastCalledWith('Failed: the app stopped', { block: 'end' }));
    expect(document.activeElement).toBe([...region.querySelectorAll('article')].at(-1));
    history.replaceState(null, '', '#m2:0');
    document.dispatchEvent(new Event('scroll'));
    await waitFor(() => expect(location.hash).toBe(''));
  });

  it('keeps the address it opened while the page cannot bring that message to the top', async () => {
    const tops: Record<string, number> = { 'm2:0': 20, 'm3:0': 400 };
    place(tops);
    open(`${SESSION}#m3:0`);
    await conversation();
    await waitFor(() => expect(jumped).toEqual(['m3:0']));
    document.dispatchEvent(new Event('scroll'));
    await new Promise((done) => setTimeout(done, 300));
    expect(location.hash).toBe('#m3:0');
    tops['m3:0'] = 500;
    document.dispatchEvent(new Event('scroll'));
    await waitFor(() => expect(location.hash).toBe('#m2:0'));
  });

  it('takes focus to its last message when opened, and stops following scrolls when left', async () => {
    const shown = open();
    await conversation();
    await waitFor(() => expect(document.activeElement!.id).toBe('m4:0'));
    shown.unmount();
    history.replaceState(null, '', '#kept');
    document.dispatchEvent(new Event('scroll'));
    await new Promise((done) => setTimeout(done, 300));
    expect(location.hash).toBe('#kept');
  });

  it('says a result was shortened, and why a session failed', async () => {
    open();
    expect((await opened(/Command: cat page\.html/)).textContent).toContain('Result, shortened');
    expect((await conversation()).textContent).toContain('Failed: the app stopped');
  });

  it('shows a file link as its file and line, and links only to the web', () => {
    const text = '[login](auth.rs:12) [app](src/app.rs#L42) [src/a.rs:3](src/a.rs:3) [docs](https://example.com)';
    const { container } = render(<Markdown text={text} />);
    expect(container.textContent).toBe('login auth.rs:12 app src/app.rs#L42 src/a.rs:3 docs');
    expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual(['https://example.com']);
  });

  it('shows a formatted or unusual file link once, as written, and no footnote addresses', () => {
    const text = '[`src/a.rs`](src/a.rs)\n\n[**b.rs**](b.rs)\n\n<src/my file.rs>\n\n[x](<café.rs:3>)\n\nsee[^1]\n\n[^1]: note';
    const { container } = render(<Markdown text={text} />, { wrapper: MantineProvider });
    const lines = [...container.querySelectorAll('p')].map((line) => line.textContent);
    expect(lines.slice(0, 4)).toEqual(['src/a.rs', 'b.rs', '<src/my file.rs>', 'x café.rs:3']);
    expect(container.textContent).not.toContain('user-content');
  });

  it('says whether each task is done, without an unnamed checkbox', () => {
    const { container } = render(<Markdown text={'- [x] one\n- [ ] two'} />, { wrapper: MantineProvider });
    expect(container.querySelector('input')).toBeNull();
    expect([...container.querySelectorAll('li')].map((item) => item.textContent)).toEqual([
      '☑Done:  one',
      '☐Not done:  two',
    ]);
  });

  it('says when its address has no such message, or the session cannot be read', async () => {
    const first = open(`${SESSION}#gone`);
    await conversation();
    expect(await screen.findByText('No message at this address.')).toBeTruthy();
    first.unmount();
    open('runs/42/sessions/s9');
    expect(await screen.findByText(/no session s9 in this run/)).toBeTruthy();
  });

  it('passes an accessibility check, and is walked by keyboard', async () => {
    const user = userEvent.setup();
    open();
    const button = await call(/Command: cargo test/);
    for (let tabs = 0; document.activeElement !== button && tabs < 60; tabs += 1) await user.tab();
    expect(document.activeElement).toBe(button);
    await user.keyboard('{Enter}');
    expect(button.getAttribute('aria-expanded')).toBe('true');
    expect(document.activeElement).toBe(button);
    await user.tab();
    expect(document.getElementById(button.getAttribute('aria-controls')!)!.contains(document.activeElement)).toBe(true);
    await user.click(await call(/Edit: src\/app\.rs/));
    const found = await axe.run(document.body, { rules: { 'color-contrast': { enabled: false } } });
    expect(found.violations.map(({ id, nodes }) => `${id}: ${nodes[0].html}`)).toEqual([]);
  });
});

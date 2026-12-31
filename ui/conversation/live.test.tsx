import { act, render, screen, within } from '@testing-library/react';
import axe from 'axe-core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ticketStatus } from '../runs/sample';
import { EVERY } from '../runs/useSaved';
import { App } from '../shell/App';
import type { SavedEvent } from './events';

const RUN = '/p/sample-app/runs/42';

let streams: Record<string, SavedEvent[]>;
let cut: boolean;
let asked: string[];
let scrolled: number;

const say = (session: string, text: string, author = 'agent') => {
  const id = `${session}-m${streams[session].length}:0`;
  streams[session].push({ id, time: '2026-12-28T10:00:00Z', event: 'message', text, author });
};
const run = (session: string, call: string) =>
  streams[session].push({ id: call, time: '2026-12-28T10:00:00Z', event: 'action', call, kind: 'command', detail: call });
const answer = (session: string, call: string, text: string) =>
  streams[session].push({
    id: `${call}:result`, time: '2026-12-28T10:00:00Z', event: 'result', call, failed: false, text, shortened: false,
  });

const reply = (body: object) => new Response(JSON.stringify(body), { status: 200 });

const conversationAt = (path: string) => {
  const [, session, after] = /^\/sessions\/([^/]+?)(?:\/after\/(.+))?\.json$/.exec(path)!;
  const all = streams[session];
  const place = after ? all.findIndex(({ id }) => id === decodeURIComponent(after)) : -1;
  asked.push(path);
  return reply({ session, after: place < 0 ? null : all[place].id, events: all.slice(place + 1) });
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  streams = { s1: [], s2: [] };
  cut = false;
  asked = [];
  scrolled = 0;
  Element.prototype.scrollIntoView = () => {
    scrolled += 1;
  };
  vi.stubGlobal('fetch', async (url: string) => {
    if (cut) throw new TypeError('connection lost');
    if (!url.startsWith(RUN)) return reply({ runs: [] });
    const path = url.slice(RUN.length);
    if (path === '/status.json') return reply(ticketStatus());
    if (path === '/sessions.json') return reply({ sessions: [] });
    return conversationAt(path);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const pass = (time = 0) => act(() => vi.advanceTimersByTimeAsync(time));
const open = async (session: string) => {
  history.replaceState(null, '', `${RUN}/sessions/${session}`);
  const page = render(<App />);
  await pass();
  await pass();
  return page;
};
const conversation = (session = 's1') => screen.getByRole('region', { name: `Conversation of ${session}` });
const messages = (session?: string) =>
  [...conversation(session).querySelectorAll('article p')].map((said) => said.textContent);
const announced = () => within(conversation()).getByRole('status', { name: 'New messages' });

describe('a working session', () => {
  it('shows each message and tool call as it happens, asking only for what is new', async () => {
    say('s1', 'one');
    await open('s1');
    expect(messages()).toEqual(['one']);
    say('s1', 'two');
    run('s1', 'cargo test');
    await pass(EVERY);
    expect(messages()).toEqual(['one', 'two']);
    const call = within(conversation()).getByRole('button', { name: /Command: cargo test/ });
    act(() => call.click());
    expect(conversation().textContent).toContain('No result saved.');
    answer('s1', 'cargo test', '12 passed');
    await pass(EVERY);
    expect(call.isConnected && call.getAttribute('aria-expanded')).toBe('true');
    expect(conversation().textContent).toContain('12 passed');
    expect(asked).toEqual([
      '/sessions/s1.json',
      '/sessions/s1/after/s1-m0%3A0.json',
      '/sessions/s1/after/cargo%20test.json',
    ]);
  });

  it('starts from nothing saved', async () => {
    await open('s1');
    expect(conversation().textContent).toContain('Nothing saved yet.');
    say('s1', 'one');
    await pass(EVERY);
    expect(messages()).toEqual(['one']);
    expect(announced().textContent).toBe('New message from Agent: one');
  });

  it('never mixes with another one working at the same time', async () => {
    say('s1', 'first of s1');
    say('s2', 'first of s2');
    const page = await open('s1');
    say('s1', 'more of s1');
    say('s2', 'more of s2');
    await pass(EVERY);
    expect(messages()).toEqual(['first of s1', 'more of s1']);
    page.unmount();
    await open('s2');
    say('s1', 'last of s1');
    say('s2', 'last of s2');
    await pass(EVERY);
    expect(messages('s2')).toEqual(['first of s2', 'more of s2', 'last of s2']);
  });

  it('carries on after a lost connection and a reload with nothing repeated or missing', async () => {
    say('s1', 'one');
    const page = await open('s1');
    cut = true;
    say('s1', 'two');
    await pass(EVERY);
    expect(messages()).toEqual(['one']);
    expect(within(conversation()).getByRole('alert').textContent).toContain('Showing what was last read.');
    say('s1', 'three');
    cut = false;
    await pass(EVERY);
    expect(messages()).toEqual(['one', 'two', 'three']);
    expect(within(conversation()).queryByRole('alert')).toBeNull();
    page.unmount();
    await open('s1');
    say('s1', 'four');
    await pass(EVERY);
    expect(messages()).toEqual(['one', 'two', 'three', 'four']);
  });

  it('is shown whole when the last event the page has is gone', async () => {
    say('s1', 'one');
    say('s1', 'after the finish');
    await open('s1');
    streams.s1.pop();
    await pass(EVERY);
    expect(messages()).toEqual(['one']);
  });

  it('stops asking when left', async () => {
    const page = await open('s1');
    page.unmount();
    const before = asked.length;
    await pass(EVERY * 3);
    expect(asked.length).toBe(before);
  });
});

describe('a new message', () => {
  const endingAt = (bottom: number) =>
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      return { top: 0, bottom: this.tagName === 'MAIN' ? 600 : bottom } as DOMRect;
    });

  it('is brought into view while the one before it is in view, leaving focus where it was', async () => {
    endingAt(600);
    say('s1', 'one');
    await open('s1');
    scrolled = 0;
    const focused = document.activeElement;
    await pass(EVERY);
    expect(scrolled).toBe(0);
    say('s1', 'two');
    await pass(EVERY);
    expect(scrolled).toBe(1);
    expect(document.activeElement).toBe(focused);
  });

  it('is brought into view when it is the first, however long', async () => {
    endingAt(900);
    await open('s1');
    scrolled = 0;
    say('s1', 'one');
    await pass(EVERY);
    expect(scrolled).toBe(1);
  });

  it('is announced, without moving focus or the page of a developer reading further up', async () => {
    endingAt(900);
    say('s1', 'one');
    await open('s1');
    scrolled = 0;
    expect(announced().textContent).toBe('');
    const reading = conversation().querySelector('article')!;
    reading.focus();
    const region = announced();
    say('s1', 'two', 'developer');
    await pass(EVERY);
    expect(region.textContent).toBe('New message from Developer: two');
    const said = region.firstChild;
    say('s1', 'two', 'developer');
    await pass(EVERY);
    expect(region.firstChild).not.toBe(said);
    say('s1', 'three');
    say('s1', 'four');
    await pass(EVERY);
    expect(region.textContent).toBe('2 new messages, the last from Agent: four');
    expect(announced()).toBe(region);
    expect(document.activeElement).toBe(reading);
    expect(conversation().querySelector('article')).toBe(reading);
    expect(scrolled).toBe(0);
  });

  it('leaves the page passing an accessibility check', async () => {
    say('s1', 'one');
    await open('s1');
    say('s1', 'two');
    run('s1', 'ls');
    await pass(EVERY);
    vi.useRealTimers();
    const found = await axe.run(document.body, { rules: { 'color-contrast': { enabled: false } } });
    expect(found.violations.map(({ id, nodes }) => `${id}: ${nodes[0].html}`)).toEqual([]);
  });
});

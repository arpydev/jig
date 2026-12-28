import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../shell/App';
import { renderThemed } from '../shell/testRender';
import { blocker, issue, milestone, reply } from './sample';
import { RoadmapPage } from './RoadmapPage';

const served = (...answers: (object | string)[]) => {
  const fetched = vi.fn(async (_url: string) => {
    const answer = answers.length > 1 ? answers.shift()! : answers[0];
    return typeof answer === 'string'
      ? new Response(answer, { status: 502 })
      : new Response(JSON.stringify(answer), { status: 200 });
  });
  vi.stubGlobal('fetch', fetched);
  return fetched;
};

const sample = reply(
  [milestone('1.0', 'CLOSED'), milestone('2.1', 'OPEN', 'The page')],
  [issue(1, '1.0', { state: 'CLOSED' }), issue(2, '2.1'), issue(3, '2.1', { blockedBy: [blocker(2)] })],
  [issue(4, '2.1', { state: 'CLOSED', title: 'Done already' }), issue(5, null, { title: '<img src=x>' })],
);

afterEach(() => {
  vi.useRealTimers();
});

const page = () => renderThemed(<RoadmapPage source="roadmap.json" />);

describe('roadmap page', () => {
  it('shows up next, each release with counts and links, and folds finished work', async () => {
    served(sample);
    page();
    const next = await screen.findByRole('region', { name: 'Up next' });
    expect(next.textContent).toContain('#2 Ticket 2');
    expect(next.textContent).toContain('holds up 1 open ticket');
    const release = screen.getByRole('region', { name: '2.1' });
    expect(release.textContent).toContain('The page');
    expect(release.textContent).toContain('1 done, 2 left');
    expect(release.textContent).toContain('#3 Ticket 3 waits on #2 Ticket 2');
    const link = within(release).getAllByRole('link', { name: '#3 Ticket 3' })[0];
    expect(link.getAttribute('href')).toBe('https://example.test/issues/3');
    expect(screen.getByText(/Done already/).closest('details')!.open).toBe(false);
    expect(screen.getByRole('region', { name: '1.0', hidden: true }).closest('details')!.open).toBe(false);
  });

  it('shows a title holding a tag as text, under the tickets that need a release', async () => {
    served(sample);
    page();
    const unplanned = await screen.findByRole('region', { name: 'Needs a release' });
    expect(unplanned.textContent).toContain('#5 <img src=x>');
    expect(document.querySelector('img')).toBeNull();
  });

  it('says so when every ticket is blocked, and when there is nothing', async () => {
    served(reply([milestone('1')], [issue(1, '1', { blockedBy: [blocker(9)] })]), reply([]));
    page();
    expect((await screen.findByRole('region', { name: 'Up next' })).textContent).toContain(
      'Every open ticket in 1 is blocked',
    );
    await userEvent.setup().click(screen.getByRole('button', { name: 'Reload' }));
    expect(await screen.findByText('No milestones or open tickets yet.')).toBeTruthy();
  });

  it('reloads by keyboard with the changed data and a new time, keeping focus', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date(2026, 0, 1, 9, 0, 0));
    const fetched = served(sample, reply([milestone('3.0')], [issue(7, '3.0')]));
    page();
    await screen.findByRole('region', { name: '2.1' });
    const status = screen.getByRole('status');
    const first = status.textContent;
    expect(first).toMatch(/^Read from GitHub at /);
    vi.setSystemTime(new Date(2026, 0, 1, 10, 30, 0));
    const user = userEvent.setup();
    const button = screen.getByRole('button', { name: 'Reload' });
    await user.tab();
    expect(document.activeElement).toBe(button);
    await user.keyboard('{Enter}');
    await screen.findByRole('region', { name: '3.0' });
    expect(screen.queryByRole('region', { name: '2.1' })).toBeNull();
    expect(status.textContent).not.toBe(first);
    expect(document.activeElement).toBe(button);
    expect(fetched).toHaveBeenCalledTimes(2);
  });

  it('shows why GitHub could not be read, and no stale tickets', async () => {
    served(sample, 'gh is not logged in.');
    page();
    await screen.findByRole('region', { name: '2.1' });
    await userEvent.setup().click(screen.getByRole('button', { name: 'Reload' }));
    expect(await screen.findByText('gh is not logged in.')).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('gh is not logged in.');
    expect(screen.queryByRole('region', { name: '2.1' })).toBeNull();
  });

  it('says so when jig ui itself has stopped', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))));
    page();
    expect(await screen.findByText(/jig ui isn't answering/)).toBeTruthy();
  });
});

describe('in the app', () => {
  it('is reached from the header, with its own heading and tab title', async () => {
    const fetched = served(sample);
    history.replaceState(null, '', '/p/sample-app/');
    render(<App />);
    await userEvent.setup().click(screen.getByRole('link', { name: 'Roadmap' }));
    expect(location.pathname).toBe('/p/sample-app/roadmap');
    expect(document.title).toBe('Roadmap · sample-app · jig');
    expect(document.activeElement).toBe(screen.getByRole('heading', { level: 1, name: 'sample-app roadmap' }));
    await screen.findByRole('region', { name: 'Up next' });
    expect(fetched).toHaveBeenCalledWith('/p/sample-app/roadmap.json');
    expect(screen.queryByRole('complementary')).toBeNull();
  });

  it.each(['light', 'dark'])('has no accessibility violations in the %s theme', async (scheme) => {
    served(sample);
    localStorage.setItem('mantine-color-scheme-value', scheme);
    history.replaceState(null, '', '/p/sample-app/roadmap');
    render(<App />);
    await screen.findByRole('region', { name: 'Up next' });
    for (const details of document.querySelectorAll('details')) details.open = true;
    const found = await axe.run(document.body, { rules: { 'color-contrast': { enabled: false } } });
    expect(found.violations.map(({ id, nodes }) => `${id}: ${nodes[0].html}`)).toEqual([]);
  });
});

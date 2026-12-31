import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { describe, expect, it, vi } from 'vitest';
import { App } from './App';
import globalCss from './global.css?raw';
import treeCss from './SessionTree.module.css?raw';
import { RUN_STATES, TASK_KINDS } from './labels';

const open = (path: string) => {
  history.replaceState(null, '', path);
  render(<App />);
};

const violations = async () => {
  const found = await axe.run(document.body, { rules: { 'color-contrast': { enabled: false } } });
  return found.violations.map(({ id, nodes }) => `${id}: ${nodes[0].html}`);
};

describe('layout', () => {
  it('names the project from the address', () => {
    open('/p/sample-app/');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('sample-app sessions');
  });

  it('is walked by keyboard from the skip link through every header control', async () => {
    open('/p/sample-app/');
    const user = userEvent.setup();
    const reached: string[] = [];
    for (let step = 0; step < 8; step += 1) {
      await user.tab();
      reached.push(document.activeElement!.textContent!);
    }
    expect(reached).toEqual([
      'Skip to content',
      'Sessions',
      'Runs',
      'Components',
      'Roadmap',
      'Theme: light',
      'Hide session list',
      'Hide details',
    ]);
  });

  it('adds no history entry for the page already open', async () => {
    open('/p/sample-app/');
    const before = history.length;
    await userEvent.setup().click(screen.getByRole('link', { name: 'Sessions' }));
    expect(history.length).toBe(before);
  });

  it('moves focus to the new heading and changes the address on navigation', async () => {
    open('/p/sample-app/');
    await userEvent.setup().click(screen.getByRole('link', { name: 'Components' }));
    expect(location.pathname).toBe('/p/sample-app/components');
    expect(document.activeElement).toBe(screen.getByRole('heading', { level: 1, name: 'Components' }));
  });

  it('switches theme, says which one is on and keeps focus on the switch', async () => {
    open('/p/sample-app/');
    const button = screen.getByRole('button', { name: 'Theme: light' });
    await userEvent.setup().click(button);
    expect(button.textContent).toBe('Theme: dark');
    expect(document.documentElement.getAttribute('data-mantine-color-scheme')).toBe('dark');
    expect(document.activeElement).toBe(button);
  });
});

describe('addresses', () => {
  it('shows a project whose name holds a stray percent sign', () => {
    open('/p/100%/');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('100% sessions');
  });

  it('titles the tab with the page and the project', async () => {
    open('/p/sample-app/');
    expect(document.title).toBe('Sessions · sample-app · jig');
    await userEvent.setup().click(screen.getByRole('link', { name: 'Components' }));
    expect(document.title).toBe('Components · sample-app · jig');
  });

  it('moves focus to the heading on Back, also after a reload', () => {
    open('/p/sample-app/components');
    history.replaceState(null, '', '/p/sample-app/');
    act(() => void dispatchEvent(new PopStateEvent('popstate')));
    expect(document.activeElement).toBe(screen.getByRole('heading', { level: 1, name: 'sample-app sessions' }));
  });

  it('leaves a modified click on a page link to the browser', () => {
    open('/p/sample-app/');
    let taken: boolean | undefined;
    addEventListener(
      'click',
      (event) => {
        taken = event.defaultPrevented;
        event.preventDefault();
      },
      { once: true },
    );
    fireEvent.click(screen.getByRole('link', { name: 'Components' }), { ctrlKey: true });
    expect(taken).toBe(false);
    expect(location.pathname).toBe('/p/sample-app/');
  });
});

describe('shared look', () => {
  it('gives the page the tested colours and Mantine the reduced-motion setting', () => {
    open('/p/sample-app/');
    const styles = [...document.querySelectorAll('style')].map((style) => style.textContent).join('');
    expect(styles).toContain('--jig-accent: #3550c8');
    expect(document.documentElement.getAttribute('data-respect-reduced-motion')).toBe('true');
  });

  it('stops every transition and animation under reduced motion', () => {
    expect(globalCss).toMatch(/prefers-reduced-motion: reduce[^@]*transition-duration: 0s[^@]*animation-duration: 0s/);
  });

  it('marks the selected session with an accent edge, not the fill alone', () => {
    expect(treeCss).toMatch(/\.row\[aria-current\][^}]*border-left-color: var\(--jig-accent\)/);
  });
});

describe('sessions page', () => {
  it('has the session list and the details beside the main content as landmarks', async () => {
    vi.stubGlobal('fetch', async () => new Response('{"runs": []}'));
    open('/p/sample-app/');
    expect(screen.getByRole('region', { name: 'Session list' })).toBeTruthy();
    expect(screen.getByRole('main')).toBeTruthy();
    expect(screen.getByRole('complementary', { name: 'Session details' })).toBeTruthy();
    expect(await within(screen.getByRole('region', { name: 'Session list' })).findByText('No sessions yet.')).toBeTruthy();
  });
});

describe('side panels', () => {
  it.each([
    ['session list', 'region', 'Session list'],
    ['details', 'complementary', 'Session details'],
  ])('hides and shows the %s by keyboard, keeping focus on its button', async (name, role, landmark) => {
    open('/p/sample-app/');
    const user = userEvent.setup();
    const button = screen.getByRole('button', { name: `Hide ${name}` });
    button.focus();
    await user.keyboard('{Enter}');
    expect(screen.queryByRole(role, { name: landmark })).toBeNull();
    expect(button.textContent).toBe(`Show ${name}`);
    expect(document.activeElement).toBe(button);
    expect(await violations()).toEqual([]);
    await user.keyboard('{Enter}');
    expect(screen.getByRole(role, { name: landmark })).toBeTruthy();
  });
});

describe('component page', () => {
  it('names every state and task kind in text', () => {
    open('/p/sample-app/components');
    for (const name of [...RUN_STATES.map((state) => state.name), ...TASK_KINDS])
      expect(screen.getAllByText(name, { selector: 'span' }).length).toBeGreaterThan(0);
  });

  it('colours each badge with its own state or kind', () => {
    open('/p/sample-app/components');
    const badge = (section: string, name: string) =>
      within(screen.getByRole('region', { name: section })).getByText(name).closest<HTMLElement>('.mantine-Badge-root')!
        .outerHTML;
    for (const { id, name } of RUN_STATES) expect(badge('Run states', name)).toContain(`var(--jig-state-${id})`);
    for (const kind of TASK_KINDS) expect(badge('Task kinds', kind)).toContain(`var(--jig-kind-${kind})`);
  });

  it('shows an allowance that is current, missing and out of date', () => {
    open('/p/sample-app/components');
    for (const reading of [/resets in 2h 10m/, /5-hour: not available/, /reset time passed, so this is old/])
      expect(screen.getAllByText(reading).length).toBeGreaterThan(0);
  });

  it('shows the layout controls in each state, and an empty and a long session tree', () => {
    open('/p/sample-app/components');
    for (const name of ['Current page', 'Another page', 'Skip to content'])
      expect(screen.getAllByRole('link', { name }).length).toBeGreaterThan(0);
    expect(screen.getByRole('link', { name: 'Current page' }).getAttribute('aria-current')).toBe('page');
    for (const name of ['Hide sample panel', 'Show sample panel'])
      expect(screen.getByRole('button', { name })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: /^Theme: / }).length).toBe(2);
    expect(screen.getByText('No sessions yet.')).toBeTruthy();
    expect(screen.getByRole('button', { name: /very long session title/ })).toBeTruthy();
  });
});

describe.each(['light', 'dark'])('%s theme', (scheme) => {
  it.each(['/p/sample-app/', '/p/sample-app/components'])('has no accessibility violations at %s', async (path) => {
    localStorage.setItem('mantine-color-scheme-value', scheme);
    open(path);
    expect(document.documentElement.getAttribute('data-mantine-color-scheme')).toBe(scheme);
    expect(await violations()).toEqual([]);
  });
});

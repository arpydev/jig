import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { describe, expect, it } from 'vitest';
import { App } from './App';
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

  it('is walked by keyboard from the skip link to the theme switch', async () => {
    open('/p/sample-app/');
    const user = userEvent.setup();
    const reached: string[] = [];
    for (let step = 0; step < 4; step += 1) {
      await user.tab();
      reached.push(document.activeElement!.textContent!);
    }
    expect(reached).toEqual(['Skip to content', 'Sessions', 'Components', 'Theme: light']);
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

describe('sessions page', () => {
  it('has the session list and the details beside the main content as landmarks', () => {
    open('/p/sample-app/');
    expect(screen.getByRole('region', { name: 'Session list' })).toBeTruthy();
    expect(screen.getByRole('main')).toBeTruthy();
    expect(screen.getByRole('complementary', { name: 'Session details' })).toBeTruthy();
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
});

describe.each(['light', 'dark'])('%s theme', (scheme) => {
  it.each(['/p/sample-app/', '/p/sample-app/components'])('has no accessibility violations at %s', async (path) => {
    localStorage.setItem('mantine-color-scheme-value', scheme);
    open(path);
    expect(document.documentElement.getAttribute('data-mantine-color-scheme')).toBe(scheme);
    expect(await violations()).toEqual([]);
  });
});

import { MantineProvider } from '@mantine/core';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { SessionTree, type Session } from './SessionTree';
import { renderThemed } from './testRender';

const sessions: Session[] = [
  {
    id: 'a',
    title: 'Add export',
    state: 'in-session',
    kind: 'feature',
    tokens: 182_400,
    seconds: 4320,
    children: [{ id: 'a1', title: 'Explore the code', state: 'finished', tokens: 900, seconds: 42 }],
  },
  { id: 'b', title: 'Fix the date', state: 'unknown', kind: 'fix' },
];

const tree = (onSelect = () => {}) => renderThemed(<SessionTree sessions={sessions} selected="a" onSelect={onSelect} />);

describe('session tree', () => {
  it('lists child sessions under their parent with state, tokens and run time', () => {
    tree();
    const parent = screen.getByRole('button', { name: /^Add export/ });
    expect(parent.textContent).toMatch(/In session.*feature.*182k tokens.*1h 12m/);
    const children = within(parent.closest('li')!).getByRole('list', { name: 'Child sessions of Add export' });
    expect(within(children).getByRole('button').textContent).toMatch(/Finished.*900 tokens.*42s/);
  });

  it('shows sessions at any depth', () => {
    const deep: Session = { id: 'c', title: 'Grandchild', state: 'ready' };
    renderThemed(
      <SessionTree
        sessions={[{ ...sessions[0], children: [{ ...sessions[0].children![0], children: [deep] }] }]}
        onSelect={() => {}}
      />,
    );
    const list = screen.getByRole('list', { name: 'Child sessions of Explore the code' });
    expect(within(list).getByRole('button', { name: /Grandchild/ })).toBeTruthy();
  });

  it('rounds large token counts and uneven run times', () => {
    renderThemed(
      <SessionTree
        sessions={[{ id: 'x', title: 'Big', state: 'ready', tokens: 999_999, seconds: 42.6789 }]}
        onSelect={() => {}}
      />,
    );
    expect(screen.getByRole('button').textContent).toMatch(/1\.0M tokens43s/);
  });

  it('says usage is not recorded rather than showing zero', () => {
    tree();
    expect(screen.getByRole('button', { name: /Fix the date/ }).textContent).toMatch(/Unknown.*not recorded/);
  });

  it('marks the selected session', () => {
    tree();
    expect(screen.getByRole('button', { name: /^Add export/ }).getAttribute('aria-current')).toBe('true');
  });

  it('is walked and chosen by keyboard, children after their parent', async () => {
    const onSelect = vi.fn();
    tree(onSelect);
    const user = userEvent.setup();
    await user.tab();
    await user.tab();
    await user.tab();
    await user.keyboard('{Enter}');
    await user.tab();
    await user.keyboard(' ');
    expect(onSelect.mock.calls).toEqual([['a1'], ['b']]);
  });
});

const at = (id: string, state: Session['state'], children?: Session[]): Session => ({ id, title: id, state, children });

const deep = (last: Session['state'] = 'in-session') => [
  at('top', 'in-session', [at('mid', 'finished', [at('low', last)]), at('side', 'waiting')]),
];

describe('a branch', () => {
  const toggle = (id: string) => screen.getByRole('button', { name: new RegExp(`sessions under ${id}`) });
  const rows = () =>
    screen.getAllByRole('button', { name: /Level/ }).map((row) => /^[a-z]+/.exec(row.textContent!)![0]);

  it('collapses by keyboard, and then says how many under it are working and waiting', async () => {
    renderThemed(<SessionTree sessions={deep()} onSelect={() => {}} />);
    const user = userEvent.setup();
    expect(toggle('top').getAttribute('aria-expanded')).toBe('true');
    expect(toggle('top').textContent).not.toMatch(/working/);
    await user.tab();
    await user.tab();
    await user.keyboard('{Enter}');
    expect(document.activeElement).toBe(toggle('top'));
    expect(toggle('top').getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByRole('button', { name: 'Show sessions under top, 1 working, 1 waiting' })).toBeTruthy();
    expect(rows()).toEqual(['top']);
    await user.keyboard(' ');
    expect(rows()).toEqual(['top', 'mid', 'low', 'side']);
  });

  it('says the level of each row', () => {
    renderThemed(<SessionTree sessions={deep()} onSelect={() => {}} />);
    const levels = screen
      .getAllByRole('button', { name: /Level/ })
      .map((row) => /Level \d/.exec(row.textContent!)![0]);
    expect(levels).toEqual(['Level 1', 'Level 2', 'Level 3', 'Level 2']);
  });

  it('stays closed until another session in it starts waiting, and then opens without moving focus', async () => {
    const shown = (sessions: Session[]) => (
      <MantineProvider>
        <SessionTree sessions={sessions} onSelect={() => {}} />
      </MantineProvider>
    );
    const { rerender } = render(shown(deep()));
    const user = userEvent.setup();
    await user.click(toggle('mid'));
    await user.click(toggle('top'));
    rerender(shown(deep()));
    expect(rows()).toEqual(['top']);
    rerender(shown(deep('waiting')));
    expect(rows()).toEqual(['top', 'mid', 'low', 'side']);
    expect(document.activeElement).toBe(toggle('top'));
    await user.click(toggle('top'));
    rerender(shown(deep('waiting')));
    expect(rows()).toEqual(['top']);
    rerender(shown(deep()));
    rerender(shown(deep('waiting')));
    expect(rows()).toEqual(['top', 'mid', 'low', 'side']);
  });

  it('keeps the branches inside it closed when it is closed and opened', async () => {
    renderThemed(<SessionTree sessions={deep()} onSelect={() => {}} />);
    const user = userEvent.setup();
    await user.click(toggle('mid'));
    await user.click(toggle('top'));
    await user.click(toggle('top'));
    expect(rows()).toEqual(['top', 'mid', 'side']);
  });

  it('shows the details it is given in place of tokens and time', () => {
    const one = { ...at('one', 'waiting'), details: ['Model: opus', 'Context: not recorded'] };
    renderThemed(<SessionTree sessions={[one]} onSelect={() => {}} />);
    const shown = screen.getByRole('button').textContent;
    expect(shown).toMatch(/Model: opus.*Context: not recorded/);
    expect(shown).not.toMatch(/tokens|time/);
  });
});

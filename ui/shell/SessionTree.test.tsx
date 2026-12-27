import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { SessionTree, type Session } from './SessionTree';
import { renderThemed } from './testRender';

const sessions: Session[] = [
  {
    id: 'a',
    title: 'Add export',
    state: 'session',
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
    const parent = screen.getByRole('button', { name: /Add export/ });
    expect(parent.textContent).toMatch(/In session.*feature.*182k tokens.*1h 12m/);
    const children = within(parent.closest('li')!).getByRole('list', { name: 'Child sessions of Add export' });
    expect(within(children).getByRole('button').textContent).toMatch(/Finished.*900 tokens.*42s/);
  });

  it('says usage is not recorded rather than showing zero', () => {
    tree();
    expect(screen.getByRole('button', { name: /Fix the date/ }).textContent).toMatch(/Unknown.*not recorded/);
  });

  it('marks the selected session', () => {
    tree();
    expect(screen.getByRole('button', { name: /Add export/ }).getAttribute('aria-current')).toBe('true');
  });

  it('is walked and chosen by keyboard, children after their parent', async () => {
    const onSelect = vi.fn();
    tree(onSelect);
    const user = userEvent.setup();
    await user.tab();
    await user.tab();
    await user.keyboard('{Enter}');
    await user.tab();
    await user.keyboard(' ');
    expect(onSelect.mock.calls).toEqual([['a1'], ['b']]);
  });
});

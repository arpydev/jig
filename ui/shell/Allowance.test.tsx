import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Allowance } from './Allowance';
import { renderThemed } from './testRender';

const panel = () => screen.getByRole('group', { name: 'Claude allowance' }).textContent;

describe('Claude allowance', () => {
  it('reads each window in words, with when it resets', () => {
    renderThemed(<Allowance fiveHour={{ used: 42, resetsIn: 7800 }} weekly={{ used: 93 }} />);
    expect(panel()).toContain('5-hour: 42% used, resets in 2h 10m');
    expect(panel()).toContain('Weekly: 93% used, nearly used up');
    expect(screen.getByRole('progressbar', { name: '5-hour allowance used' }).getAttribute('aria-valuenow')).toBe('42');
  });

  it('rounds the share used and says a reading past its reset time is old', () => {
    renderThemed(<Allowance fiveHour={{ used: 42.33333, resetsIn: -60 }} />);
    expect(panel()).toContain('5-hour: 42% used, reset time passed, so this is old');
  });

  it('says a window with no reading is not available and draws no bar for it', () => {
    renderThemed(<Allowance />);
    expect(panel()).toContain('5-hour: not available');
    expect(panel()).toContain('Weekly: not available');
    expect(screen.queryByRole('progressbar')).toBeNull();
  });
});

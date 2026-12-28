import { DEFAULT_THEME } from '@mantine/core';
import { describe, expect, it } from 'vitest';
import { RUN_STATES, TASK_KINDS } from './labels';
import { cssVariables, palette, type Palette } from './theme';

const channel = (hex: string) => {
  const value = parseInt(hex, 16) / 255;
  return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
};
const luminance = (color: string) => {
  const [r, g, b] = color.slice(1).match(/\w\w/g)!.map(channel);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
};

const textPairs = (p: Palette): [string, string][] => {
  const surfaces = [p.body, p.panel, p.selected];
  const onSurfaces = [p.text, p.muted, p.accent, p.error, ...TASK_KINDS.map((kind) => p.kinds[kind])];
  return [
    ...surfaces.flatMap((surface) => onSurfaces.map((ink): [string, string] => [ink, surface])),
    ...RUN_STATES.map(({ id }): [string, string] => [p.states[id].ink, p.states[id].fill]),
    [p.onAccent, p.accent],
  ];
};

describe.each(['light', 'dark'] as const)('%s palette', (scheme) => {
  it('gives every text colour WCAG AA contrast on each surface it sits on', () => {
    const low = textPairs(palette[scheme]).filter(([ink, surface]) => contrast(ink, surface) < 4.5);
    expect(low).toEqual([]);
  });

  it('gives a text field border 3:1 against each surface', () => {
    const p = palette[scheme];
    expect([p.body, p.panel].filter((surface) => contrast(p.fieldLine, surface) < 3)).toEqual([]);
  });

  it('gives each run state and each task kind a colour of its own', () => {
    const p = palette[scheme];
    expect(new Set(RUN_STATES.map(({ id }) => p.states[id].ink)).size).toBe(RUN_STATES.length);
    expect(new Set(TASK_KINDS.map((kind) => p.kinds[kind])).size).toBe(TASK_KINDS.length);
  });

  it("draws Mantine's text, surfaces and errors from the tested palette", () => {
    const p = palette[scheme];
    expect(cssVariables(DEFAULT_THEME)[scheme]).toMatchObject({
      '--mantine-color-body': p.panel,
      '--mantine-color-text': p.text,
      '--mantine-color-dimmed': p.muted,
      '--mantine-color-placeholder': p.muted,
      '--mantine-color-default': p.panel,
      '--mantine-color-default-hover': p.selected,
      '--mantine-color-default-color': p.text,
      '--mantine-color-anchor': p.accent,
      '--mantine-color-error': p.error,
    });
  });
});

it('names the run states as `jig runs` does', () => {
  expect(RUN_STATES.map(({ id }) => id)).toEqual(['in-session', 'waiting', 'ready', 'finished', 'unknown']);
});

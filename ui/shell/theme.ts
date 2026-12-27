import { createTheme, type CSSVariablesResolver } from '@mantine/core';
import type { RunState, TaskKind } from './labels';

export type Palette = {
  body: string;
  panel: string;
  selected: string;
  line: string;
  fieldLine: string;
  text: string;
  muted: string;
  accent: string;
  onAccent: string;
  error: string;
  states: Record<RunState, { ink: string; fill: string }>;
  kinds: Record<TaskKind, string>;
};

export const palette: Record<'light' | 'dark', Palette> = {
  light: {
    body: '#f7f8fa',
    panel: '#ffffff',
    selected: '#eceffc',
    line: '#dde1e8',
    fieldLine: '#7d8595',
    text: '#171b22',
    muted: '#565e6d',
    accent: '#3550c8',
    onAccent: '#ffffff',
    error: '#b3261e',
    states: {
      session: { ink: '#0b57d0', fill: '#e3edff' },
      waiting: { ink: '#8a4b00', fill: '#ffefd2' },
      ready: { ink: '#146c2e', fill: '#dcf4e1' },
      finished: { ink: '#4a5160', fill: '#e8eaee' },
      unknown: { ink: '#a1185a', fill: '#fde5f0' },
    },
    kinds: { feature: '#6b2fbf', fix: '#b3261e', refactor: '#00696d', docs: '#745b00', chore: '#55606e' },
  },
  dark: {
    body: '#0e1116',
    panel: '#151a22',
    selected: '#1e2740',
    line: '#2a313d',
    fieldLine: '#6b7587',
    text: '#e4e8ef',
    muted: '#9aa4b5',
    accent: '#9db1ff',
    onAccent: '#151a22',
    error: '#ffb4ab',
    states: {
      session: { ink: '#a8c7ff', fill: '#12315f' },
      waiting: { ink: '#ffc876', fill: '#4a2c05' },
      ready: { ink: '#8fdc9f', fill: '#0f3d1d' },
      finished: { ink: '#c3c8d2', fill: '#2e333d' },
      unknown: { ink: '#ffafd2', fill: '#57133a' },
    },
    kinds: { feature: '#d3b4ff', fix: '#ffb4ab', refactor: '#6fdce1', docs: '#e9c95b', chore: '#bdc7d6' },
  },
};

const variables = (p: Palette): Record<string, string> => ({
  '--mantine-color-body': p.panel,
  '--mantine-color-text': p.text,
  '--mantine-color-dimmed': p.muted,
  '--mantine-color-placeholder': p.muted,
  '--mantine-color-default': p.panel,
  '--mantine-color-default-hover': p.selected,
  '--mantine-color-default-color': p.text,
  '--mantine-color-default-border': p.line,
  '--mantine-color-anchor': p.accent,
  '--mantine-color-error': p.error,
  '--jig-surface': p.body,
  '--jig-panel': p.panel,
  '--jig-selected': p.selected,
  '--jig-line': p.line,
  '--jig-field-line': p.fieldLine,
  '--jig-muted': p.muted,
  '--jig-accent': p.accent,
  '--jig-on-accent': p.onAccent,
  ...Object.fromEntries(
    Object.entries(p.states).flatMap(([state, { ink, fill }]) => [
      [`--jig-state-${state}`, ink],
      [`--jig-state-${state}-fill`, fill],
    ]),
  ),
  ...Object.fromEntries(Object.entries(p.kinds).map(([kind, ink]) => [`--jig-kind-${kind}`, ink])),
});

export const cssVariables: CSSVariablesResolver = () => ({
  variables: {},
  light: variables(palette.light),
  dark: variables(palette.dark),
});

export const theme = createTheme({
  respectReducedMotion: true,
  fontFamily: 'system-ui, sans-serif',
  fontFamilyMonospace: 'ui-monospace, monospace',
  defaultRadius: 'sm',
});

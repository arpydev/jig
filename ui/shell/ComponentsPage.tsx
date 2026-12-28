import { Button, Group, Stack, Text, TextInput } from '@mantine/core';
import { useState, type ReactNode } from 'react';
import { Allowance } from './Allowance';
import classes from './App.module.css';
import { KindBadge, StateBadge } from './Badges';
import { RUN_STATES, TASK_KINDS } from './labels';
import { PanelToggle } from './PanelToggle';
import { SessionTree, type Session } from './SessionTree';
import { ThemeSwitch } from './ThemeSwitch';

const samples: Session[] = [
  {
    id: 'parent',
    title: 'Add export to the report page',
    state: 'in-session',
    kind: 'feature',
    tokens: 182_400,
    seconds: 4320,
    children: [
      { id: 'child', title: 'Explore the report code', state: 'finished', tokens: 31_000, seconds: 180 },
      { id: 'idle', title: 'Review the change', state: 'ready' },
    ],
  },
  {
    id: 'long',
    title: `A very long session title ${'that keeps on going '.repeat(8)}with_one_unbroken_identifier_at_its_end`,
    state: 'waiting',
    kind: 'refactor',
  },
];

function Section({ name, children }: { name: string; children: ReactNode }) {
  return (
    <section aria-label={name}>
      <h2>{name}</h2>
      {children}
    </section>
  );
}

export function ComponentsPage() {
  const [selected, setSelected] = useState('parent');
  return (
    <Stack>
      <Section name="Run states">
        <Group>
          {RUN_STATES.map(({ id }) => (
            <StateBadge key={id} state={id} />
          ))}
        </Group>
      </Section>
      <Section name="Task kinds">
        <Group>
          {TASK_KINDS.map((kind) => (
            <KindBadge key={kind} kind={kind} />
          ))}
        </Group>
      </Section>
      <Section name="Buttons">
        <Group>
          <Button color="var(--jig-accent)" c="var(--jig-on-accent)">
            Primary
          </Button>
          <Button variant="default">Secondary</Button>
          <Button variant="default" disabled>
            Disabled
          </Button>
        </Group>
      </Section>
      <Section name="Navigation and panels">
        <Group>
          <a className={classes.link} href="#navigation" aria-current="page">
            Current page
          </a>
          <a className={classes.link} href="#navigation">
            Another page
          </a>
          <a className={classes.skip} href="#content">
            Skip to content
          </a>
          <ThemeSwitch />
          {[true, false].map((shown) => (
            <PanelToggle key={String(shown)} panel="content" name="sample panel" shown={shown} onToggle={() => {}} />
          ))}
        </Group>
        <Text size="xs" c="dimmed" mt={4}>
          The skip link shows when the keyboard reaches it.
        </Text>
      </Section>
      <Section name="Text fields">
        <Group align="flex-start">
          <TextInput label="Empty" placeholder="Reply to this run" />
          <TextInput label="With an error" error="Say something first" />
          <TextInput label="Disabled" disabled />
        </Group>
      </Section>
      <Section name="Allowance">
        <Group align="flex-start" grow>
          <Allowance fiveHour={{ used: 42, resetsIn: 7800 }} weekly={{ used: 93, resetsIn: 187_200 }} />
          <Allowance />
          <Allowance fiveHour={{ used: 61, resetsIn: 0 }} weekly={{ used: 12, resetsIn: 0 }} />
        </Group>
      </Section>
      <Section name="Session tree">
        <SessionTree sessions={samples} selected={selected} onSelect={setSelected} />
      </Section>
      <Section name="Empty session tree">
        <SessionTree sessions={[]} onSelect={setSelected} />
      </Section>
    </Stack>
  );
}

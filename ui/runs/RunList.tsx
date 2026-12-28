import { Button, NativeSelect, SegmentedControl, Stack, Text, TextInput } from '@mantine/core';
import { useEffect, useId, useRef } from 'react';
import { StateBadge } from '../shell/Badges';
import { RUN_STATES } from '../shell/labels';
import { PageLink } from '../shell/PageLink';
import {
  byState,
  dateOf,
  EVERYTHING,
  filtered,
  KINDS,
  progressOf,
  searchFor,
  sessionsOf,
  stateOf,
  waitsFor,
  type Filters,
  type Run,
} from './runs';
import classes from './Runs.module.css';

type Link = (name: string) => { href: string; onOpen: () => void };

const longDay = (day: string) =>
  new Date(`${day}T00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

export function DateOf({ run }: { run: Run }) {
  const date = dateOf(run);
  if (!date) return <>No date recorded</>;
  return (
    <>
      {date.name} <time dateTime={date.day}>{longDay(date.day)}</time>
    </>
  );
}

function Row({ run, link }: { run: Run; link: Link }) {
  return (
    <li className={classes.row}>
      <div className={classes.title}>
        <PageLink data-run={run.run} className={classes.link} {...link(run.run)}>
          {run.run}
          {run.title && ` ${run.title}`}
        </PageLink>
        <StateBadge state={stateOf(run)} />
      </div>
      {run.checkpoint && <div className={classes.waits}>{waitsFor(run.checkpoint)}</div>}
      {run.problem && <div className={classes.problem}>Can't be read in full: {run.problem}</div>}
      <ul className={classes.facts}>
        <li>{KINDS[run.kind]}</li>
        {!run.problem && <li>{progressOf(run)}</li>}
        {stateOf(run) !== 'finished' && <li>{run.sessions ? `Sessions: ${sessionsOf(run)}` : sessionsOf(run)}</li>}
        <li>
          <DateOf run={run} />
        </li>
      </ul>
    </li>
  );
}

const Rows = ({ runs, link, label }: { runs: Run[]; link: Link; label?: string }) => (
  <ul className={classes.rows} aria-label={label}>
    {runs.map((run) => (
      <Row key={`${run.kind} ${run.run}`} run={run} link={link} />
    ))}
  </ul>
);

function Group({ name, runs, link }: { name: string; runs: Run[]; link: Link }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={classes.group}>
      <h2 id={id} className={classes.name}>
        {name} ({runs.length})
      </h2>
      {runs.length ? <Rows runs={runs} link={link} /> : <Text c="dimmed">No runs.</Text>}
    </section>
  );
}

const choices = (all: string, names: [string, string][]) => [
  { value: '', label: all },
  ...names.map(([value, label]) => ({ value, label })),
];

type FilterProps = { filters: Filters; onFilter: (change: Partial<Filters>) => void };

function FilterBar({ filters, onFilter }: FilterProps) {
  const field = (name: 'find' | 'kind' | 'state' | 'from' | 'to') => ({
    value: filters[name],
    onChange: (event: { currentTarget: { value: string } }) => onFilter({ [name]: event.currentTarget.value }),
  });
  return (
    <search className={classes.filters} aria-label="Find a run">
      <TextInput label="Search" type="search" className={classes.search} {...field('find')} />
      <NativeSelect label="Kind" data={choices('Every kind', Object.entries(KINDS))} {...field('kind')} />
      <NativeSelect
        label="State"
        data={choices(
          'Every state',
          RUN_STATES.map(({ id, name }) => [id, name]),
        )}
        {...field('state')}
      />
      <TextInput label="From" type="date" {...field('from')} />
      <TextInput label="To" type="date" {...field('to')} />
      <SegmentedControl
        aria-label="Show runs"
        value={filters.view}
        onChange={(view) => onFilter({ view: view === 'state' ? 'state' : 'list' })}
        data={[
          { value: 'list', label: 'As a list' },
          { value: 'state', label: 'By state' },
        ]}
      />
    </search>
  );
}

const counted = (shown: number, all: number, undated: number) => {
  const left = undated ? ` ${undated} more with no date recorded.` : '';
  return `${shown} of ${all} ${all === 1 ? 'run' : 'runs'} shown.${left}`;
};

export const focusRow = (name?: string) => {
  const rows = [...document.querySelectorAll<HTMLElement>('[data-run]')];
  rows.find((row) => row.dataset.run === name)?.focus();
};

type Props = FilterProps & { runs?: Run[]; problem?: string; link: Link };

export function RunList({ runs, problem, filters, onFilter, link }: Props) {
  const held = useRef<string>(undefined);
  const { shown, undated } = filtered(runs ?? [], filters);
  const narrowed = searchFor({ ...filters, view: 'list' }) !== '';
  useEffect(() => {
    if (held.current && document.activeElement === document.body) focusRow(held.current);
  }, [runs]);

  return (
    <Stack
      className={classes.runs}
      onFocus={({ target }) => (held.current = target.dataset.run)}
      onBlur={() => (held.current = undefined)}
    >
      <FilterBar filters={filters} onFilter={onFilter} />
      {problem && (
        <Text role="alert" fw={700}>
          {problem}
        </Text>
      )}
      <div className={classes.said}>
        <Text role="status" size="sm" c="dimmed">
          {runs ? counted(shown.length, runs.length, undated) : !problem && 'Reading runs…'}
        </Text>
        {narrowed && (
          <Button size="compact-sm" variant="default" onClick={() => onFilter({ ...EVERYTHING, view: filters.view })}>
            Clear filters
          </Button>
        )}
      </div>
      {runs?.length === 0 && <Text>No runs yet. `jig implement` starts one for a ticket.</Text>}
      {filters.view === 'list' && shown.length > 0 && <Rows runs={shown} link={link} label="Runs" />}
      {filters.view === 'state' && runs && runs.length > 0 && (
        <div className={classes.dashboard}>
          {byState(shown, filters.state).map((group) => (
            <Group key={group.state} name={group.name} runs={group.runs} link={link} />
          ))}
        </div>
      )}
      {shown.some((run) => run.sessions && stateOf(run) !== 'finished') && (
        <Text size="sm" c="dimmed">
          Subagents are counted from events saved when a stage ends, so some of a stage in progress can be missing.
        </Text>
      )}
    </Stack>
  );
}

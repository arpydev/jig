import { useEffect, useRef, useState } from 'react';
import { RunList } from './RunList';
import { RunPage } from './RunPage';
import { filtersIn, searchFor, type Run } from './runs';
import { useSaved } from './useSaved';

type Props = { base: string; run?: string; onGo: (to: string) => void };

export function RunsPage({ base, run, onGo }: Props) {
  const list = useSaved<{ runs: Run[] }>(`${base}runs.json`);
  const [filters, setFilters] = useState(() => filtersIn(run ? '' : location.search));
  const opened = useRef<string>(undefined);
  const search = searchFor(filters);

  useEffect(() => {
    if (!run) history.replaceState(history.state, '', `${base}runs${search}`);
  }, [base, run, search]);
  useEffect(() => {
    if (run) opened.current = run;
    else [...document.querySelectorAll<HTMLElement>('[data-run]')].find((row) => row.dataset.run === opened.current)?.focus();
  }, [run]);

  const address = (name: string) => `runs/${encodeURIComponent(name)}`;
  if (run)
    return (
      <RunPage
        key={run}
        source={`${base}${address(run)}/status.json`}
        listed={list.data?.runs.filter((each) => each.run === run)}
        back={{ href: `${base}runs${search}`, onOpen: () => onGo('runs') }}
      />
    );
  return (
    <RunList
      runs={list.data?.runs}
      problem={list.problem}
      filters={filters}
      onFilter={(change) => setFilters((now) => ({ ...now, ...change }))}
      link={(name) => ({ href: base + address(name), onOpen: () => onGo(address(name)) })}
    />
  );
}

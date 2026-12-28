import { useEffect, useRef, useState } from 'react';
import { focusRow, RunList } from './RunList';
import { RunPage } from './RunPage';
import { filtersIn, searchFor, type Run } from './runs';
import { useSaved } from './useSaved';

type Props = { base: string; run?: string; session?: string; onGo: (to: string) => void };

export function RunsPage({ base, run, session, onGo }: Props) {
  const list = useSaved<{ runs: Run[] }>(`${base}runs.json`);
  const [filters, setFilters] = useState(() => filtersIn(run ? '' : location.search));
  const opened = useRef<string>(undefined);
  const search = searchFor(filters);

  useEffect(() => {
    if (!run) history.replaceState(history.state, '', `${base}runs${search}`);
  }, [base, run, search]);
  useEffect(() => {
    if (run) opened.current = run;
    else focusRow(opened.current);
  }, [run]);

  const address = (name: string) => `runs/${encodeURIComponent(name)}`;
  if (run)
    return (
      <RunPage
        key={run}
        folder={`${base}${address(run)}`}
        selected={session}
        onSelect={(id) => onGo(`${address(run)}/sessions/${encodeURIComponent(id)}`)}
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

import '@mantine/core/styles.css';
import './global.css';
import { MantineProvider, Text } from '@mantine/core';
import { useEffect, useRef, useState } from 'react';
import { takeKey } from '../actions/key';
import { Allowance } from './Allowance';
import { RunsPage } from '../runs/RunsPage';
import { RoadmapPage } from '../roadmap/RoadmapPage';
import { ComponentsPage } from './ComponentsPage';
import { PageLink } from './PageLink';
import { PanelToggle } from './PanelToggle';
import { SessionTree } from './SessionTree';
import { cssVariables, theme } from './theme';
import { ThemeSwitch } from './ThemeSwitch';
import classes from './App.module.css';

const decoded = (text: string) => {
  try {
    return decodeURIComponent(text);
  } catch {
    return text;
  }
};

const PAGES = { '': 'Sessions', runs: 'Runs', components: 'Components', roadmap: 'Roadmap' } as const;

const isPage = (name: string): name is keyof typeof PAGES => Object.hasOwn(PAGES, name);

const address = () => {
  const [, , project = '', page = '', run = '', , session = ''] = location.pathname.split('/');
  const known = isPage(page) ? page : '';
  const runs = known === 'runs';
  return { project: decoded(project), page: known, run: runs ? decoded(run) : '', session: runs ? decoded(session) : '' };
};

function Layout() {
  const [{ project, page, run, session }, setAddress] = useState(address);
  const [shown, setShown] = useState({ list: true, details: true });
  const content = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const navigated = useRef(false);
  const base = `/p/${encodeURIComponent(project)}/`;

  useEffect(() => {
    const onPop = () => {
      navigated.current = true;
      setAddress(address());
    };
    addEventListener('popstate', onPop);
    return () => removeEventListener('popstate', onPop);
  }, []);
  useEffect(() => {
    document.title = `${run ? `Run ${run}` : PAGES[page]} · ${project} · jig`;
  }, [page, project, run]);
  useEffect(() => {
    const placed = content.current?.contains(document.activeElement);
    if (navigated.current && !placed) heading.current?.focus();
  }, [page, run]);

  const go = (to: string) => {
    history.pushState(null, '', base + to);
    navigated.current = true;
    setAddress(address());
  };

  const link = (to: keyof typeof PAGES) => (
    <PageLink
      className={classes.link}
      href={base + to}
      aria-current={page === to ? (run ? 'true' : 'page') : undefined}
      onOpen={() => {
        if (page !== to || run) go(to);
      }}
    >
      {PAGES[to]}
    </PageLink>
  );

  const toggle = (panel: 'list' | 'details', name: string) => (
    <PanelToggle
      panel={panel}
      name={name}
      shown={shown[panel]}
      onToggle={() => setShown((now) => ({ ...now, [panel]: !now[panel] }))}
    />
  );

  return (
    <div className={classes.page}>
      <a className={classes.skip} href="#content">
        Skip to content
      </a>
      <header className={classes.header}>
        <Text span ff="monospace" fw={700} className={classes.project}>
          jig / {project}
        </Text>
        <nav aria-label="Pages" className={classes.nav}>
          {link('')}
          {link('runs')}
          {link('components')}
          {link('roadmap')}
        </nav>
        <ThemeSwitch />
        {!page && toggle('list', 'session list')}
        {!page && toggle('details', 'details')}
      </header>
      <div className={page ? undefined : classes.panes}>
        {!page && (
          <section id="list" className={`${classes.side} ${classes.list}`} aria-label="Session list" hidden={!shown.list}>
            <SessionTree sessions={[]} onSelect={() => {}} />
            <Allowance />
          </section>
        )}
        <main ref={content} id="content" className={classes.main}>
          <h1 ref={heading} tabIndex={-1} className={classes.heading}>
            {run ? `Run ${run}` : page === 'components' ? PAGES.components : `${project} ${page || 'sessions'}`}
          </h1>
          {page === 'runs' && <RunsPage base={base} run={run} session={session} onGo={go} />}
          {page === '' && <Text c="dimmed">Choose a session to read it.</Text>}
          {page === 'components' && <ComponentsPage />}
          {page === 'roadmap' && <RoadmapPage source={`${base}roadmap.json`} />}
        </main>
        {!page && (
          <aside id="details" className={`${classes.side} ${classes.details}`} aria-label="Session details" hidden={!shown.details}>
            <Text c="dimmed">No session chosen.</Text>
          </aside>
        )}
      </div>
    </div>
  );
}

export function App() {
  useState(takeKey);
  return (
    <MantineProvider theme={theme} cssVariablesResolver={cssVariables} defaultColorScheme="auto">
      <Layout />
    </MantineProvider>
  );
}

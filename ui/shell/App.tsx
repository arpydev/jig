import '@mantine/core/styles.css';
import './global.css';
import { MantineProvider, Text } from '@mantine/core';
import { useEffect, useRef, useState } from 'react';
import { takeKey } from '../actions/key';
import { RunsPage } from '../runs/RunsPage';
import { RoadmapPage } from '../roadmap/RoadmapPage';
import { SessionsPage } from '../sessions/SessionsPage';
import { ComponentsPage } from './ComponentsPage';
import { PageLink } from './PageLink';
import { PanelToggle } from './PanelToggle';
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

const isNarrow = () => matchMedia('(max-width: 860px)').matches;

const address = () => {
  const [, , project = '', page = '', run = '', , session = ''] = location.pathname.split('/');
  const known = isPage(page) ? page : '';
  const runs = known === 'runs';
  return {
    project: decoded(project),
    page: runs && session ? ('' as const) : known,
    run: runs ? decoded(run) : '',
    session: runs ? decoded(session) : '',
  };
};

function Layout() {
  const [{ project, page, run, session }, setAddress] = useState(address);
  const [shown, setShown] = useState(() => ({ list: !session || !isNarrow(), details: !isNarrow() }));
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
    document.title = `${session ? `Session of run ${run}` : run ? `Run ${run}` : PAGES[page]} · ${project} · jig`;
  }, [page, project, run, session]);
  useEffect(() => {
    if (navigated.current && isNarrow()) setShown({ list: !session, details: false });
  }, [page, run, session]);
  useEffect(() => {
    const placed = content.current?.contains(document.activeElement);
    if (navigated.current && !placed) heading.current?.focus();
  }, [page, run, session]);

  const go = (to: string) => {
    history.pushState(null, '', base + to);
    navigated.current = true;
    setAddress(address());
  };

  const choose = (to: string) => {
    if (location.pathname !== base + to) go(to);
    else if (isNarrow()) {
      setShown({ list: false, details: false });
      heading.current?.focus({ preventScroll: true });
    }
  };

  const title = (
    <h1 ref={heading} tabIndex={-1} className={classes.heading}>
      {page && run ? `Run ${run}` : page === 'components' ? PAGES.components : `${project} ${page || 'sessions'}`}
    </h1>
  );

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
    <div className={`${classes.page} ${page ? '' : classes.fixed}`}>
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
      {page ? (
        <main ref={content} id="content" className={classes.main}>
          {title}
          {page === 'runs' && <RunsPage base={base} run={run} onGo={go} />}
          {page === 'components' && <ComponentsPage />}
          {page === 'roadmap' && <RoadmapPage source={`${base}roadmap.json`} />}
        </main>
      ) : (
        <div className={classes.panes}>
          <SessionsPage
            {...{ base, run, session, shown, content }}
            heading={title}
            onGo={go}
            onChoose={choose}
          />
        </div>
      )}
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

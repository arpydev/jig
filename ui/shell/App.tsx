import '@mantine/core/styles.css';
import './global.css';
import { MantineProvider, Text } from '@mantine/core';
import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { Allowance } from './Allowance';
import { RoadmapPage } from '../roadmap/RoadmapPage';
import { ComponentsPage } from './ComponentsPage';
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

const address = () => {
  const [, , project = '', page = ''] = location.pathname.split('/');
  return { project: decoded(project), page: page === 'components' || page === 'roadmap' ? page : '' } as const;
};

const PAGES = { '': 'Sessions', components: 'Components', roadmap: 'Roadmap' } as const;

function Layout() {
  const [{ project, page }, setAddress] = useState(address);
  const [shown, setShown] = useState({ list: true, details: true });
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
    document.title = `${PAGES[page]} · ${project} · jig`;
  }, [page, project]);
  useEffect(() => {
    if (navigated.current) heading.current?.focus();
  }, [page]);

  const link = (to: string, name: string) => (
    <a
      className={classes.link}
      href={base + to}
      aria-current={page === to ? 'page' : undefined}
      onClick={(event: MouseEvent) => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return;
        event.preventDefault();
        if (page === to) return;
        history.pushState(null, '', base + to);
        navigated.current = true;
        setAddress(address());
      }}
    >
      {name}
    </a>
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
          {link('', PAGES[''])}
          {link('components', PAGES.components)}
          {link('roadmap', PAGES.roadmap)}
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
        <main id="content" className={classes.main}>
          <h1 ref={heading} tabIndex={-1} className={classes.heading}>
            {page === 'components' ? PAGES.components : `${project} ${page || 'sessions'}`}
          </h1>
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
  return (
    <MantineProvider theme={theme} cssVariablesResolver={cssVariables} defaultColorScheme="auto">
      <Layout />
    </MantineProvider>
  );
}

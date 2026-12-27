import '@mantine/core/styles.css';
import { Button, MantineProvider, Text, useComputedColorScheme, useMantineColorScheme } from '@mantine/core';
import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { ComponentsPage } from './ComponentsPage';
import { cssVariables, theme } from './theme';
import classes from './App.module.css';

const address = () => {
  const [, , project = '', page = ''] = location.pathname.split('/');
  return { project: decodeURIComponent(project), page: page === 'components' ? page : '' };
};

function ThemeSwitch() {
  const { setColorScheme } = useMantineColorScheme();
  const scheme = useComputedColorScheme('light');
  return (
    <Button variant="default" size="xs" onClick={() => setColorScheme(scheme === 'light' ? 'dark' : 'light')}>
      Theme: {scheme}
    </Button>
  );
}

function Layout() {
  const [{ project, page }, setAddress] = useState(address);
  const heading = useRef<HTMLHeadingElement>(null);
  const navigated = useRef(false);
  const base = `/p/${encodeURIComponent(project)}/`;

  useEffect(() => {
    const onPop = () => setAddress(address());
    addEventListener('popstate', onPop);
    return () => removeEventListener('popstate', onPop);
  }, []);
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
        history.pushState(null, '', base + to);
        navigated.current = true;
        setAddress(address());
      }}
    >
      {name}
    </a>
  );

  return (
    <div className={classes.page}>
      <a className={classes.skip} href="#content">
        Skip to content
      </a>
      <header className={classes.header}>
        <Text span ff="monospace" fw={700}>
          jig / {project}
        </Text>
        <nav aria-label="Pages" className={classes.nav}>
          {link('', 'Sessions')}
          {link('components', 'Components')}
        </nav>
        <ThemeSwitch />
      </header>
      <div className={page ? undefined : classes.panes}>
        {!page && (
          <section className={classes.side} aria-label="Session list">
            <Text c="dimmed">No runs to show yet.</Text>
          </section>
        )}
        <main id="content" className={classes.main}>
          <h1 ref={heading} tabIndex={-1} className={classes.heading}>
            {page ? 'Components' : `${project} sessions`}
          </h1>
          {page ? <ComponentsPage /> : <Text c="dimmed">Choose a session to read it.</Text>}
        </main>
        {!page && (
          <aside className={classes.side} aria-label="Session details">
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

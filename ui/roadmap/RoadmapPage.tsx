import { Button, Group, Stack, Text } from '@mantine/core';
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { roadmap, type Blocker, type Next, type Page, type Release, type Split } from './roadmap';
import classes from './RoadmapPage.module.css';

type Read = { pages?: Page[]; said: string; failed?: boolean };

const STOPPED = "jig ui isn't answering. Run `jig ui` again and open its new link.";

const fetched = async (source: string): Promise<Read> => {
  try {
    const response = await fetch(source);
    if (!response.ok) return { said: (await response.text()).trim(), failed: true };
    const pages: Page[] = await response.json();
    return { pages, said: `Read from GitHub at ${new Date().toLocaleTimeString()}.` };
  } catch {
    return { said: STOPPED, failed: true };
  }
};

const Ticket = ({ ticket }: { ticket: Blocker }) => (
  <a className={classes.link} href={ticket.url}>
    #{ticket.number} {ticket.title}
  </a>
);

const Tickets = ({ tickets }: { tickets: Blocker[] }) => (
  <ul>
    {tickets.map((ticket) => (
      <li key={ticket.url}>
        <Ticket ticket={ticket} />
      </li>
    ))}
  </ul>
);

const Open = ({ ready, waiting }: Split) => (
  <>
    {ready.length > 0 && (
      <>
        <h3 className={classes.group}>Can start</h3>
        <Tickets tickets={ready} />
      </>
    )}
    {waiting.length > 0 && (
      <>
        <h3 className={classes.group}>Waiting</h3>
        <ul>
          {waiting.map(({ ticket, blockers }) => (
            <li key={ticket.url}>
              <Ticket ticket={ticket} /> waits on{' '}
              {blockers.map((blocker, index) => (
                <span key={blocker.url}>
                  {index > 0 && ', '}
                  <Ticket ticket={blocker} />
                </span>
              ))}
            </li>
          ))}
        </ul>
      </>
    )}
  </>
);

function Section({ name, children }: { name: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={classes.section}>
      <h2 id={id} className={classes.name}>
        {name}
      </h2>
      {children}
    </section>
  );
}

const why = ({ release, holds, tied }: Extract<Next, { holds: number }>) => {
  const held = holds === 1 ? '1 open ticket' : `${holds || 'no'} open tickets`;
  const tie = tied.length ? `, tying ${tied.map((n) => `#${n}`).join(', ')}; the lowest number goes first` : '';
  return `Nothing blocks it, and it directly holds up ${held}, the most in ${release}${tie}.`;
};

const UpNext = ({ next }: { next: Next }) => (
  <Section name="Up next">
    {next.ticket ? (
      <>
        <Text fw={700}>
          <Ticket ticket={next.ticket} />
        </Text>
        <Text size="sm">{why(next)}</Text>
      </>
    ) : (
      <Text>Every open ticket in {next.release} is blocked.</Text>
    )}
  </Section>
);

const Milestone = (release: Release) => (
  <Section name={release.title}>
    {release.description && <Text size="sm">{release.description}</Text>}
    <Text size="sm" c="dimmed">
      {release.done.length} done, {release.ready.length + release.waiting.length} left
    </Text>
    <Open ready={release.ready} waiting={release.waiting} />
    {release.done.length > 0 && (
      <details>
        <summary className={classes.summary}>{release.done.length} finished</summary>
        <Tickets tickets={release.done} />
      </details>
    )}
  </Section>
);

const Roadmap = ({ pages }: { pages: Page[] }) => {
  const { releases, unplanned, next } = roadmap(pages);
  const closed = releases.filter((release) => release.closed);
  const needsRelease = unplanned.ready.length + unplanned.waiting.length > 0;
  return (
    <>
      {next && <UpNext next={next} />}
      {releases
        .filter((release) => !release.closed)
        .map((release) => (
          <Milestone key={release.title} {...release} />
        ))}
      {needsRelease && (
        <Section name="Needs a release">
          <Open {...unplanned} />
        </Section>
      )}
      {closed.length > 0 && (
        <details>
          <summary className={classes.summary}>Closed releases ({closed.length})</summary>
          {closed.map((release) => (
            <Milestone key={release.title} {...release} />
          ))}
        </details>
      )}
      {!releases.length && !needsRelease && <Text>No milestones or open tickets yet.</Text>}
    </>
  );
};

export function RoadmapPage({ source }: { source: string }) {
  const [read, setRead] = useState<Read>({ said: 'Reading GitHub…' });
  const asked = useRef(0);

  const load = useCallback(async () => {
    const turn = ++asked.current;
    setRead((now) => ({ pages: now.pages, said: 'Reading GitHub…' }));
    const answer = await fetched(source);
    if (turn === asked.current) setRead(answer);
  }, [source]);

  useEffect(() => void load(), [load]);

  return (
    <Stack className={classes.roadmap}>
      <Group>
        <Button variant="default" onClick={() => void load()}>
          Reload
        </Button>
        <Text role="status" size="sm" c={read.failed ? undefined : 'dimmed'} fw={read.failed ? 700 : undefined}>
          {read.said}
        </Text>
      </Group>
      {read.pages && <Roadmap pages={read.pages} />}
    </Stack>
  );
}

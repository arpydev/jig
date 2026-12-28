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
  <ul className={classes.chips}>
    {tickets.map((ticket) => (
      <li key={ticket.url} className={classes.chip}>
        <Ticket ticket={ticket} />
      </li>
    ))}
  </ul>
);

const Open = ({ ready, waiting }: Split) => (
  <div className={classes.columns}>
    {ready.length > 0 && (
      <div>
        <h3 className={classes.group}>Can start</h3>
        <Tickets tickets={ready} />
      </div>
    )}
    {waiting.length > 0 && (
      <div className={classes.waiting}>
        <h3 className={classes.group}>Waiting</h3>
        <ul className={classes.chips}>
          {waiting.map(({ ticket, blockers }) => (
            <li key={ticket.url} className={classes.chip}>
              <Ticket ticket={ticket} />
              <div className={classes.blockers}>
                after{' '}
                {blockers.map((blocker, index) => (
                  <span key={blocker.url}>
                    {index > 0 && ', '}
                    <a className={classes.link} href={blocker.url} aria-label={`#${blocker.number} ${blocker.title}`}>
                      #{blocker.number}
                    </a>
                  </span>
                ))}
              </div>
            </li>
          ))}
        </ul>
      </div>
    )}
  </div>
);

type SectionProps = { name: string; className?: string; beside?: ReactNode; children: ReactNode };

function Section({ name, className = classes.section, beside, children }: SectionProps) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={className}>
      <div className={classes.header}>
        <h2 id={id} className={classes.name}>
          {name}
        </h2>
        {beside}
      </div>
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
  <Section name="Up next" className={classes.next}>
    {next.ticket ? (
      <>
        <p className={classes.nextTicket}>
          <Ticket ticket={next.ticket} />
        </p>
        <Text size="sm" c="dimmed">
          {why(next)}
        </Text>
      </>
    ) : (
      <Text>Every open ticket in {next.release} is blocked.</Text>
    )}
  </Section>
);

const left = ({ ready, waiting }: Split) => ready.length + waiting.length;

const Figure = ({ name, value }: { name: string; value: number }) => (
  <div className={classes.figure}>
    <dt>{name}</dt>
    <dd>{value}</dd>
  </div>
);

const Figures = ({ releases, current }: { releases: Release[]; current?: Release }) => {
  const open = releases.filter((release) => !release.closed).length;
  return (
    <dl className={classes.figures}>
      {current && <Figure name={`left in ${current.title}`} value={left(current)} />}
      <Figure name="left in all releases" value={releases.reduce((sum, release) => sum + left(release), 0)} />
      <Figure name={open === 1 ? 'open release' : 'open releases'} value={open} />
    </dl>
  );
};

const Milestone = (release: Release) => {
  const done = release.done.length;
  const total = done + left(release);
  return (
    <Section
      name={release.title}
      beside={
        <>
          <Text size="sm" c="dimmed" className={classes.description}>
            {release.description}
          </Text>
          <Text size="sm" c="dimmed">
            {done} done, {left(release)} left
          </Text>
        </>
      }
    >
      <div className={classes.progress} aria-hidden="true">
        <div style={{ width: `${total ? (100 * done) / total : 0}%` }} />
      </div>
      <Open ready={release.ready} waiting={release.waiting} />
      {done > 0 && (
        <details className={classes.finished}>
          <summary className={classes.summary}>{done} finished</summary>
          <Tickets tickets={release.done} />
        </details>
      )}
    </Section>
  );
};

const Roadmap = ({ pages }: { pages: Page[] }) => {
  const { releases, unplanned, next } = roadmap(pages);
  const closed = releases.filter((release) => release.closed);
  const needsRelease = unplanned.ready.length + unplanned.waiting.length > 0;
  return (
    <>
      {next && <UpNext next={next} />}
      {releases.length > 0 && (
        <Figures releases={releases} current={releases.find((release) => release.title === next?.release)} />
      )}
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

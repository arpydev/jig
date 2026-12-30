import { Stack, Text } from '@mantine/core';
import { useId, type ReactNode } from 'react';
import { Resume } from '../actions/Resume';
import { Conversation } from '../conversation/Conversation';
import { StateBadge } from '../shell/Badges';
import { PageLink } from '../shell/PageLink';
import { DateOf } from './RunList';
import { RunSessions } from './RunSessions';
import { KINDS, sessionsOf, stateOf, waitsFor, type Run } from './runs';
import classes from './Runs.module.css';
import {
  approvalText,
  flat,
  nextText,
  shownValue,
  type SpecStatus,
  type SpecTicket,
  type Status,
  type TicketStatus,
} from './status';
import { useSaved } from './useSaved';

function Section({ name, children }: { name: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={classes.group}>
      <h2 id={id} className={classes.name}>
        {name}
      </h2>
      {children}
    </section>
  );
}

type Fact = [string, unknown];

const ifSaid = (name: string, value: unknown): Fact[] => (value ? [[name, value]] : []);

const Facts = ({ facts }: { facts: Fact[] }) => (
  <dl className={classes.details}>
    {facts.map(([name, value]) => (
      <div key={name}>
        <dt>{name}</dt>
        <dd>{shownValue(value)}</dd>
      </div>
    ))}
  </dl>
);

const Steps = ({ steps }: { steps: { id: string; label?: string; state: string; reason?: string | null }[] }) => (
  <ol className={classes.steps}>
    {steps.map(({ id, label, state, reason }) => (
      <li key={id} aria-current={state === 'current' ? 'step' : undefined}>
        <strong>{id}</strong>
        {label && ` (step ${label})`}: {state}
        {reason && `, ${reason}`}
      </li>
    ))}
  </ol>
);

const Lines = ({ lines, none }: { lines: string[]; none: string }) =>
  lines.length ? (
    <ul className={classes.lines}>
      {lines.map((line, at) => (
        <li key={at}>{line}</li>
      ))}
    </ul>
  ) : (
    <Text c="dimmed">{none}</Text>
  );

const listed = (names: string[]) => names.join(', ') || 'none';

const Ticket = ({ ticket }: { ticket: SpecTicket }) => (
  <li className={classes.row}>
    <strong>
      {ticket.id} {ticket.title}
    </strong>
    <Facts
      facts={[
        ['Status', ticket.status],
        ...ifSaid('Blocked because', ticket.blockedWhy),
        ...ifSaid('Behind a blocked ticket', ticket.behindBlocked && 'yes'),
        ['Blocked by', listed(ticket.blockedBy)],
        ['Waiting for', listed(ticket.waitingFor)],
        ['Branch', ticket.branch],
        ['Worktree', ticket.worktree],
      ]}
    />
  </li>
);

const TicketDetails = ({ status }: { status: TicketStatus }) => (
  <Section name="Phases">
    <Steps steps={status.phases} />
  </Section>
);

const SpecDetails = ({ status }: { status: SpecStatus }) => (
  <>
    <Section name="Tickets">
      {status.tickets.length ? (
        <ul className={classes.rows}>
          {status.tickets.map((ticket) => (
            <Ticket key={ticket.id} ticket={ticket} />
          ))}
        </ul>
      ) : (
        <Text c="dimmed">No tickets.</Text>
      )}
    </Section>
    <Section name="Steps">
      <Steps steps={status.steps} />
    </Section>
    <Section name="Notes">
      <Lines lines={status.notes.map(({ kind, text }) => `${kind}: ${text}`)} none="No notes." />
    </Section>
  </>
);

const RECORDS: Record<string, string> = {
  handoff: 'Handoff',
  frictionLog: 'Friction log',
  agents: 'Agents',
  decisions: 'Decisions',
};

const ownFacts = (status: Status): Fact[] =>
  status.kind === 'ticket'
    ? [
        ['Phase', `${status.phase} (stage ${status.stage})`],
        ['Host', status.host],
        ...ifSaid('Next host', status.nextHost),
        ['Finished', status.finished ?? 'not finished'],
      ]
    : [];

const Details = ({ status }: { status: Status }) => (
  <>
    <Section name="Status">
      <Facts
        facts={[
          ['Kind', KINDS[status.kind]],
          ...ownFacts(status),
          ['Branch', status.branch],
          ['Worktree', status.worktree],
          ['Autonomy level', status.autonomyLevel],
          ['Start commit', status.startCommit],
          ['End commit', status.endCommit],
        ]}
      />
    </Section>
    <Section name="Next">
      <Lines lines={status.next.map(nextText)} none="Nothing left to do." />
    </Section>
    <Section name="Checkpoints that need your yes">
      <Lines lines={status.approvals.map(approvalText)} none="None right now." />
    </Section>
    {status.kind === 'ticket' ? <TicketDetails status={status} /> : <SpecDetails status={status} />}
    <Section name="Workflow settings">
      <Facts facts={flat(status.settings, '').map(([name, value]) => [name || 'Settings', value])} />
    </Section>
    <Section name="Records">
      <Facts facts={Object.entries(status.records).map(([name, path]) => [RECORDS[name] ?? name, path])} />
    </Section>
  </>
);

const Summary = ({ run }: { run: Run }) => (
  <div className={classes.summary}>
    {run.title && <p className={classes.runTitle}>{run.title}</p>}
    <div className={classes.title}>
      <StateBadge state={stateOf(run)} />
      <Text span size="sm" c="dimmed">
        <DateOf run={run} />
      </Text>
      {stateOf(run) !== 'finished' && (
        <Text span size="sm" c="dimmed">
          {run.sessions ? `Sessions: ${sessionsOf(run)}` : sessionsOf(run)}
        </Text>
      )}
    </div>
    {run.checkpoint && <div className={classes.waits}>{waitsFor(run.checkpoint)}</div>}
  </div>
);

type Props = {
  folder: string;
  listed?: Run[];
  back: { href: string; onOpen: () => void };
  selected?: string;
  onSelect: (session: string) => void;
};

export function RunPage({ folder, listed: found, back, selected, onSelect }: Props) {
  const { data, problem } = useSaved<Status>(`${folder}/status.json`);
  const run = found?.length === 1 ? found[0] : undefined;
  return (
    <Stack className={classes.runs}>
      <PageLink className={classes.back} {...back}>
        All runs
      </PageLink>
      {run && <Summary run={run} />}
      {!!found?.length && (
        <Resume folder={folder} run={found[0].run} unfinished={found.some((each) => stateOf(each) !== 'finished')} />
      )}
      {problem && (
        <div role="alert" className={classes.problem}>
          <strong>{data ? 'Showing what was last read.' : "This run can't be shown."}</strong> {problem}
        </div>
      )}
      {!data && !problem && <Text role="status">Reading the run…</Text>}
      {data && <RunSessions source={`${folder}/sessions.json`} selected={selected} onSelect={onSelect} />}
      {data && selected && (
        <Conversation
          key={selected}
          session={selected}
          source={`${folder}/sessions/${encodeURIComponent(selected)}`}
        />
      )}
      {data && <Details status={data} />}
    </Stack>
  );
}

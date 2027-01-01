import { Text } from '@mantine/core';
import { useCallback, useState, type ReactNode, type Ref } from 'react';
import { Conversation } from '../conversation/Conversation';
import { ReplyBox } from '../conversation/ReplyBox';
import type { Run } from '../runs/runs';
import { useSaved, type Saved } from '../runs/useSaved';
import { Allowance } from '../shell/Allowance';
import { PageLink } from '../shell/PageLink';
import { SessionDetails } from './SessionDetails';
import { RunThread, titleOf, type ReadSessions } from './RunThread';
import classes from './Sessions.module.css';
import { nameOf, shortId } from './thread';

type Props = {
  base: string;
  run: string;
  session: string;
  shown: { list: boolean; details: boolean };
  content: Ref<HTMLElement>;
  heading: ReactNode;
  onGo: (to: string) => void;
  onChoose: (to: string) => void;
};

type Listing = Saved<{ runs: Run[] }>;

function ListState({ data, problem }: Listing) {
  if (problem)
    return (
      <Text role="alert" size="sm" c="var(--mantine-color-error)">
        {data ? 'Showing what was last read.' : "The runs can't be listed."} {problem}
      </Text>
    );
  if (!data)
    return (
      <Text role="status" size="sm">
        Reading the runs…
      </Text>
    );
  return data.runs.length ? null : (
    <Text size="sm" c="dimmed">
      No sessions yet.
    </Text>
  );
}

const whyNoDetails = (run: string, listing: Listing, read?: ReadSessions) => {
  if (listing.data && !listing.data.runs.some((each) => each.run === run)) return `There is no run ${run}.`;
  if (read?.data) return `Run ${run} has no such session.`;
  const problem = read?.problem ?? listing.problem;
  return problem ? `The details can't be shown. ${problem}` : 'Reading the details…';
};

export function SessionsPage({ base, run, session, shown, content, heading, onGo, onChoose }: Props) {
  const listing: Listing = useSaved(`${base}runs.json`);
  const [read, setRead] = useState<ReadSessions & { run: string }>();
  const [asked, setAsked] = useState<{ run: string; from: string }>();
  const from = `${run}/${session}`;
  const onRead = useCallback((found: ReadSessions) => setRead({ run, ...found }), [run]);
  const folder = (name: string) => `runs/${encodeURIComponent(name)}`;
  const ofRun = read?.run === run ? read : undefined;
  const chosen = ofRun?.data?.sessions.find((each) => each.session === session);
  const chosenRun = listing.data?.runs.find((each) => each.run === run);
  const addressOf = (id: string) => `${folder(run)}/sessions/${encodeURIComponent(id)}`;
  const name = chosen ? nameOf(chosen) : shortId(session);
  return (
    <>
      <section
        id="list"
        className={`${classes.side} ${classes.list}`}
        data-alone={!session || undefined}
        aria-label="Session list"
        hidden={!shown.list}
      >
        <div className={classes.runs}>
          <ListState {...listing} />
          {!!listing.data?.runs.length && (
            <ul className={classes.threads} aria-label="Runs">
              {listing.data.runs.map((each) => (
                <RunThread
                  key={`${each.kind} ${each.run}`}
                  run={each}
                  source={`${base}${folder(each.run)}/sessions.json`}
                  selected={each === chosenRun ? session : undefined}
                  isAsked={asked?.run === each.run && asked.from === from}
                  onAsk={(now) => setAsked(now ? { run: each.run, from } : undefined)}
                  onSelect={(id) => onChoose(`${folder(each.run)}/sessions/${encodeURIComponent(id)}`)}
                  onRead={onRead}
                />
              ))}
            </ul>
          )}
        </div>
        <Allowance />
      </section>
      <main ref={content} id="content" className={classes.main}>
        {heading}
        {session ? (
          <Conversation
            key={`${run}/${session}`}
            name={name}
            source={base + addressOf(session)}
          >
            {(events) => (
              <ReplyBox
                folder={base + folder(run)}
                session={session}
                name={name}
                events={events}
                hrefOf={(id) => base + addressOf(id)}
                onOpen={(id) => onChoose(addressOf(id))}
              />
            )}
          </Conversation>
        ) : (
          <Text c="dimmed">Choose a session to read it.</Text>
        )}
      </main>
      <aside
        id="details"
        className={`${classes.side} ${classes.details}`}
        aria-label="Session details"
        hidden={!shown.details}
      >
        {!session && <Text c="dimmed">No session chosen.</Text>}
        {session && !chosen && <Text c="dimmed">{whyNoDetails(run, listing, ofRun)}</Text>}
        {chosen && (
          <SessionDetails
            session={chosen}
            run={
              <PageLink className={classes.link} href={base + folder(run)} onOpen={() => onGo(folder(run))}>
                {chosenRun ? titleOf(chosenRun) : run}
              </PageLink>
            }
          />
        )}
      </aside>
    </>
  );
}

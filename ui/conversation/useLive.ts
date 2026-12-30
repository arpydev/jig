import { useEffect, useState } from 'react';
import { repeat, STOPPED } from '../runs/useSaved';
import type { SavedEvent } from './events';

type Live = { events?: SavedEvent[]; fresh: SavedEvent[]; problem?: string };
type Reply = { after: string | null; events: SavedEvent[] };

export function useLive(source: string): Live {
  const [live, setLive] = useState<Live>({ fresh: [] });

  useEffect(() => {
    let events: SavedEvent[] | undefined;

    const take = (reply: Reply) => {
      const carriesOn = events !== undefined && reply.after === (events.at(-1)?.id ?? null);
      const fresh = carriesOn ? reply.events : [];
      if (!carriesOn) events = reply.events;
      else if (fresh.length) events = [...events!, ...fresh];
      const shown = events;
      setLive((now) =>
        now.events === shown && !now.problem ? now : { events: shown, fresh: fresh.length ? fresh : now.fresh },
      );
    };
    const fail = (problem: string) => setLive((now) => (now.problem === problem ? now : { ...now, problem }));

    return repeat(async (left) => {
      const last = events?.at(-1)?.id;
      const address = last === undefined ? source : `${source}/after/${encodeURIComponent(last)}`;
      try {
        const response = await fetch(`${address}.json`);
        const text = await response.text();
        if (left()) return;
        if (response.ok) take(JSON.parse(text) as Reply);
        else fail(text.trim());
      } catch {
        if (!left()) fail(STOPPED);
      }
    });
  }, [source]);

  return live;
}

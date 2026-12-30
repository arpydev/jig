import { useEffect, useRef, useState } from 'react';
import { repeat, STOPPED } from '../runs/useSaved';
import { actionKey } from './key';

export type Action = { state: 'idle' } | { state: 'running' } | { state: 'done'; ok: boolean; said: string };

const same = (one: Action, other?: Action) => JSON.stringify(one) === JSON.stringify(other);

const refused = (said: string): Action => ({ state: 'done', ok: false, said });

export function useAction(folder: string, name: string) {
  const [action, setAction] = useState<Action>({ state: 'idle' });
  const [sending, setSending] = useState(false);
  const busy = useRef(false);
  const presses = useRef(0);
  const server = useRef<Action | undefined>({ state: 'idle' });

  const showServer = (read: Action) => {
    server.current = read;
    setAction(read);
  };

  useEffect(
    () =>
      repeat(async (left) => {
        const before = presses.current;
        try {
          const response = await fetch(`${folder}/action.json`);
          if (!response.ok) return;
          const read: Action = await response.json();
          const current = !left() && !busy.current && before === presses.current;
          if (current && !same(read, server.current)) showServer(read);
        } catch {
          return;
        }
      }),
    [folder],
  );

  const send = async () => {
    try {
      const response = await fetch(`${folder}/${name}`, {
        method: 'POST',
        headers: { 'Jig-Action-Key': actionKey() },
      });
      if (response.ok) showServer(await response.json());
      else setAction(refused((await response.text()).trim()));
    } catch {
      server.current = undefined;
      setAction(refused(STOPPED));
    }
  };

  const press = async () => {
    if (busy.current || action.state === 'running') return;
    busy.current = true;
    presses.current += 1;
    setSending(true);
    await send();
    busy.current = false;
    setSending(false);
  };

  const shown: Action = sending ? { state: 'running' } : action;
  return { action: shown, press };
}

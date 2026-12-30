import { useEffect, useRef, useState } from 'react';
import { repeat, STOPPED } from '../runs/useSaved';
import { actionKey } from './key';

export type Action = { state: 'idle' } | { state: 'running' } | { state: 'done'; ok: boolean; said: string };

const refused = (said: string): Action => ({ state: 'done', ok: false, said });

export function useAction(folder: string, name: string) {
  const [action, setAction] = useState<Action>({ state: 'idle' });
  const [sending, setSending] = useState(false);
  const busy = useRef(false);
  const presses = useRef(0);

  useEffect(
    () =>
      repeat(async (left) => {
        const before = presses.current;
        try {
          const response = await fetch(`${folder}/action.json`);
          if (!response.ok) return;
          const read: Action = await response.json();
          if (!left() && !busy.current && before === presses.current) setAction(read);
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
      setAction(response.ok ? await response.json() : refused((await response.text()).trim()));
    } catch {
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

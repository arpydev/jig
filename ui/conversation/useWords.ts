import { useEffect, useRef, useState } from 'react';
import { actionKey } from '../actions/key';
import { repeat, STOPPED } from '../runs/useSaved';

export type Message = { id: string; words: string; state: 'on its way' | 'not read' };

export type Box = {
  takes: 'reply' | 'interject' | 'no';
  question: { launch: string; turn: number } | null;
  session: string | null;
  why: string | null;
  command: string | null;
  messages: Message[];
};

type Saved = { box?: Box; problem?: string; read?: boolean };

const after = (now: Saved, box: Box): Saved => {
  const kept = new Set(box.messages.map(({ id }) => id));
  const gone = now.box?.messages.some(({ id, state }) => state === 'on its way' && !kept.has(id));
  return { box, read: gone || now.read };
};

export function useWords(folder: string) {
  const [saved, setSaved] = useState<Saved>({});
  const [refused, setRefused] = useState('');
  const [sending, setSending] = useState(false);
  const busy = useRef(false);
  const sends = useRef(0);
  const polled = useRef<string | undefined>(undefined);

  useEffect(() => {
    polled.current = undefined;
    return repeat(async (left) => {
      const before = sends.current;
      try {
        const response = await fetch(`${folder}/words.json`);
        const text = (await response.text()).trim();
        if (left() || busy.current || before !== sends.current || text === polled.current) return;
        polled.current = text;
        if (!response.ok) setSaved((now) => ({ ...now, problem: text }));
        else {
          const box: Box = JSON.parse(text);
          setSaved((now) => after(now, box));
        }
      } catch {
        if (left()) return;
        polled.current = undefined;
        setSaved((now) => ({ ...now, problem: STOPPED }));
      }
    });
  }, [folder]);

  const post = async (body: object) => {
    try {
      const response = await fetch(`${folder}/words`, {
        method: 'POST',
        headers: { 'Jig-Action-Key': actionKey() },
        body: JSON.stringify(body),
      });
      const text = (await response.text()).trim();
      if (!response.ok) setRefused(text);
      else {
        const box: Box = JSON.parse(text);
        polled.current = undefined;
        setSaved((now) => ({ ...after(now, box), read: false }));
      }
      return response.ok;
    } catch {
      setRefused(STOPPED);
      return false;
    }
  };

  const send = async (words: string, replaces?: string) => {
    const question = saved.box?.question;
    if (busy.current || !question || !words.trim()) return false;
    busy.current = true;
    sends.current += 1;
    setSending(true);
    setRefused('');
    const sent = await post({ words, ...question, replaces });
    busy.current = false;
    setSending(false);
    return sent;
  };

  return { ...saved, refused, sending, send };
}

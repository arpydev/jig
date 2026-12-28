import { useEffect, useState } from 'react';

export type Saved<T> = { data?: T; problem?: string };

export const EVERY = 2000;

const STOPPED = "jig ui isn't answering. Run `jig ui` again and open its new link.";

export function useSaved<T>(source: string): Saved<T> {
  const [saved, setSaved] = useState<Saved<T>>({});

  useEffect(() => {
    let left = false;
    let timer: ReturnType<typeof setTimeout>;
    let last: string | undefined;

    const show = (text: string, ok: boolean) => {
      const read = `${ok} ${text}`;
      if (left || read === last) return;
      last = read;
      setSaved((now) => (ok ? { data: JSON.parse(text) } : { data: now.data, problem: text }));
    };
    const read = async () => {
      try {
        const response = await fetch(source);
        show((await response.text()).trim(), response.ok);
      } catch {
        show(STOPPED, false);
      }
      if (!left) timer = setTimeout(() => void read(), EVERY);
    };

    void read();
    return () => {
      left = true;
      clearTimeout(timer);
    };
  }, [source]);

  return saved;
}

import { useEffect, useState } from 'react';

export type Saved<T> = { data?: T; problem?: string };

export const EVERY = 2000;

export const STOPPED = "jig ui isn't answering. Run `jig ui` again and open its new link.";

export const repeat = (read: (left: () => boolean) => Promise<void>) => {
  let gone = false;
  let timer: ReturnType<typeof setTimeout>;
  const again = async () => {
    await read(() => gone);
    if (!gone) timer = setTimeout(() => void again(), EVERY);
  };
  void again();
  return () => {
    gone = true;
    clearTimeout(timer);
  };
};

export function useSaved<T>(source: string): Saved<T> {
  const [saved, setSaved] = useState<Saved<T>>({});

  useEffect(() => {
    let last: string | undefined;
    const show = (text: string, ok: boolean) => {
      const read = `${ok} ${text}`;
      if (read === last) return;
      last = read;
      setSaved((now) => (ok ? { data: JSON.parse(text) } : { data: now.data, problem: text }));
    };
    return repeat(async (left) => {
      try {
        const response = await fetch(source);
        const text = (await response.text()).trim();
        if (!left()) show(text, response.ok);
      } catch {
        if (!left()) show(STOPPED, false);
      }
    });
  }, [source]);

  return saved;
}

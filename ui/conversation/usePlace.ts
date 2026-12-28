import { useEffect, useState } from 'react';

const NEAR_TOP = 80;
const SETTLE = 150;

const named = () => {
  try {
    return decodeURIComponent(location.hash.slice(1));
  } catch {
    return location.hash.slice(1);
  }
};

const top = (element: Element) => element.getBoundingClientRect().top;

const reading = () => [...document.querySelectorAll('article[id]')].filter((each) => top(each) <= NEAR_TOP).at(-1);

export function usePlace(ready: boolean, heading: { current: HTMLElement | null }) {
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    if (!ready) return;
    const asked = named();
    const found = asked ? document.getElementById(asked) : null;
    setMissing(!!asked && !found);
    if (found) {
      found.scrollIntoView({ behavior: 'auto', block: 'start' });
      found.focus({ preventScroll: true });
    } else heading.current?.focus();
    let landed = found ? top(found) : undefined;

    let timer: ReturnType<typeof setTimeout> | undefined;
    const follow = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (found && top(found) === landed) return;
        landed = undefined;
        const message = reading();
        const place = message ? `#${message.id}` : location.pathname + location.search;
        history.replaceState(history.state, '', place);
      }, SETTLE);
    };
    document.addEventListener('scroll', follow, true);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('scroll', follow, true);
    };
  }, [ready, heading]);

  return missing;
}

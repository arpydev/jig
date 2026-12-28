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

const reading = () => {
  const all = [...document.querySelectorAll('article[id]')];
  return all.filter((each) => each.getBoundingClientRect().top <= NEAR_TOP).at(-1) ?? all[0];
};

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

    let timer: ReturnType<typeof setTimeout> | undefined;
    const follow = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        const message = reading();
        if (message) history.replaceState(history.state, '', `#${message.id}`);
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

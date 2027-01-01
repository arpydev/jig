import { useEffect, useLayoutEffect, useRef, useState } from 'react';

const NEAR = 80;
const SETTLE = 150;
const SKIPPED_TO = 'content';

type Held = { current: HTMLElement | null };

const named = () => {
  try {
    return decodeURIComponent(location.hash.slice(1));
  } catch {
    return location.hash.slice(1);
  }
};

const rect = (element: Element) => element.getBoundingClientRect();

const view = (end: Element) => {
  const { top, bottom } = rect(end.closest('main')!);
  const pinned = end.parentElement!.lastElementChild!;
  const covered = (pinned as HTMLElement).offsetHeight || 0;
  return { top: Math.max(0, top), bottom: Math.min(innerHeight, bottom) - covered };
};

const isSeen = (entry: Element, end: Element) => rect(entry).bottom <= view(end).bottom + NEAR;

const isAtEnd = (end: Element) => !end.previousElementSibling || isSeen(end.previousElementSibling, end);

const messages = (end: Element) => [...end.parentElement!.querySelectorAll('article[id]')];

const placeOf = (end: Element) => {
  if (isAtEnd(end)) return location.pathname + location.search;
  const all = messages(end);
  const reading = all.filter((each) => rect(each).top <= view(end).top + NEAR).at(-1) ?? all[0];
  return reading ? `#${reading.id}` : location.pathname + location.search;
};

function useNewest(count: number | undefined, end: Held) {
  const last = useRef<Element | null>(null);
  const wasEmpty = useRef(false);
  useLayoutEffect(() => {
    const mark = end.current;
    if (count === undefined || !mark) return;
    const before = last.current;
    last.current = mark.previousElementSibling;
    const grew = before?.isConnected && before !== last.current && isSeen(before, mark);
    if (grew || (wasEmpty.current && count > 0)) mark.scrollIntoView({ block: 'end' });
    wasEmpty.current = count === 0;
  }, [count, end]);
}

export function usePlace(count: number | undefined, heading: Held, end: Held) {
  const [missing, setMissing] = useState(false);
  const ready = count !== undefined;
  useNewest(count, end);

  useEffect(() => {
    const mark = end.current;
    if (!ready || !mark) return;
    const asked = named() === SKIPPED_TO ? '' : named();
    const found = messages(mark).find(({ id }) => id === asked);
    setMissing(!!asked && !found);
    if (found) found.scrollIntoView({ behavior: 'auto', block: 'start' });
    else mark.scrollIntoView({ block: 'end' });
    const focused = found ?? messages(mark).at(-1) ?? heading.current;
    const replying = mark.parentElement!.lastElementChild!.contains(document.activeElement);
    if (!replying) (focused as HTMLElement | null)?.focus({ preventScroll: true });
    let landed = found ? rect(found).top : undefined;

    let timer: ReturnType<typeof setTimeout> | undefined;
    const follow = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (found && rect(found).top === landed) return;
        landed = undefined;
        history.replaceState(history.state, '', placeOf(mark));
      }, SETTLE);
    };
    document.addEventListener('scroll', follow, true);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('scroll', follow, true);
    };
  }, [ready, heading, end]);

  return missing;
}

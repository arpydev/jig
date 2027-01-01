import { useEffect } from 'react';

const NEAR = 80;

export function usePinned(footer: { current: HTMLElement | null }) {
  useEffect(() => {
    const pinned = footer.current;
    const pane = pinned?.closest('main');
    if (!pinned || !pane) return;
    let height = 0;
    const watch = new ResizeObserver(() => {
      const grown = pinned.offsetHeight - height;
      height += grown;
      pane.style.scrollPaddingBottom = `${height}px`;
      const below = pane.scrollHeight - pane.scrollTop - pane.clientHeight;
      if (grown > 0 && !location.hash && below - grown <= NEAR) pane.scrollTop = pane.scrollHeight;
    });
    watch.observe(pinned);
    return () => {
      watch.disconnect();
      pane.style.scrollPaddingBottom = '';
    };
  }, [footer]);
}

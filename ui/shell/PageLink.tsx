import type { ComponentProps, MouseEvent } from 'react';

type Props = ComponentProps<'a'> & { href: string; 'data-run'?: string; onOpen: () => void };

export function PageLink({ onOpen, ...rest }: Props) {
  const onClick = (event: MouseEvent) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    onOpen();
  };
  return <a {...rest} onClick={onClick} />;
}

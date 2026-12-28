import { Button } from '@mantine/core';

type Props = { panel: string; name: string; shown: boolean; onToggle: () => void };

export function PanelToggle({ panel, name, shown, onToggle }: Props) {
  return (
    <Button variant="default" size="xs" aria-controls={panel} onClick={onToggle}>
      {shown ? 'Hide' : 'Show'} {name}
    </Button>
  );
}

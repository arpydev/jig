import { Button, useComputedColorScheme, useMantineColorScheme } from '@mantine/core';

export function ThemeSwitch() {
  const { setColorScheme } = useMantineColorScheme();
  const scheme = useComputedColorScheme('light');
  return (
    <Button variant="default" size="xs" onClick={() => setColorScheme(scheme === 'light' ? 'dark' : 'light')}>
      Theme: {scheme}
    </Button>
  );
}

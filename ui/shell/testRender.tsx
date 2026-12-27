import { MantineProvider } from '@mantine/core';
import { render } from '@testing-library/react';
import type { ReactNode } from 'react';
import { cssVariables, theme } from './theme';

export const renderThemed = (node: ReactNode) =>
  render(
    <MantineProvider theme={theme} cssVariablesResolver={cssVariables}>
      {node}
    </MantineProvider>,
  );

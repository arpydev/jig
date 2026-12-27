import { Progress, Text } from '@mantine/core';
import { runTime } from './usage';

export type Reading = { used: number; resetsIn?: number };

type Props = { fiveHour?: Reading; weekly?: Reading };

function Row({ name, reading }: { name: string; reading?: Reading }) {
  if (!reading)
    return (
      <Text size="xs" c="dimmed">
        {name}: not available
      </Text>
    );
  const low = reading.used >= 90;
  return (
    <div>
      <Text size="xs">
        {name}: {reading.used}% used
        {low && ', nearly used up'}
        {reading.resetsIn !== undefined && `, resets in ${runTime(reading.resetsIn)}`}
      </Text>
      <Progress
        mt={4}
        value={reading.used}
        color={low ? 'var(--mantine-color-error)' : 'var(--jig-accent)'}
        aria-label={`${name} allowance used`}
      />
    </div>
  );
}

export function Allowance({ fiveHour, weekly }: Props) {
  return (
    <div role="group" aria-label="Claude allowance">
      <Text size="sm" fw={600} mb={4}>
        Claude allowance
      </Text>
      <Row name="5-hour" reading={fiveHour} />
      <Row name="Weekly" reading={weekly} />
    </div>
  );
}

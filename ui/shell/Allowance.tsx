import { Progress, Text } from '@mantine/core';
import { duration } from './usage';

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
  const { resetsIn } = reading;
  return (
    <div>
      <Text size="xs">
        {name}: {Math.round(reading.used)}% used
        {low && ', nearly used up'}
        {resetsIn !== undefined &&
          (resetsIn > 0 ? `, resets in ${duration(resetsIn)}` : ', reset time passed, so this is old')}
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

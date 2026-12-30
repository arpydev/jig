import { Text, UnstyledButton, VisuallyHidden } from '@mantine/core';
import { memo, useId, useState } from 'react';
import { Code } from './Code';
import { diffLines } from './diff';
import type { Action, Result } from './events';
import classes from './Conversation.module.css';

const MARKS = { same: ' ', removed: '-', added: '+' };

const KINDS: Record<string, string> = { command: 'Command', edit: 'Edit', question: 'Question', other: 'Tool' };

function Diff({ file, change }: { file: string; change: { old: string; new: string } }) {
  return (
    <pre className={classes.code} tabIndex={0} role="group" aria-label={`Change to ${file}`} data-diff>
      <code>
        {diffLines(change.old, change.new).map(({ kind, text }, at) => (
          <span key={at} data-line={kind} className={classes[kind]}>
            {MARKS[kind]} {kind !== 'same' && <VisuallyHidden component="span">{kind}: </VisuallyHidden>}
            {text}
          </span>
        ))}
      </code>
    </pre>
  );
}

function Place({ file, line }: { file: string; line?: number }) {
  const place = line === undefined ? file : `${file}:${line}`;
  const [said, setSaid] = useState('');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(place);
      setSaid('Copied');
    } catch {
      setSaid("Couldn't copy. Select the text instead.");
    }
  };
  return (
    <div className={classes.place}>
      <code>{place}</code>
      <UnstyledButton className={classes.button} onClick={() => void copy()}>
        Copy <VisuallyHidden component="span">{place}</VisuallyHidden>
      </UnstyledButton>
      <Text span size="xs" role="status">
        {said}
      </Text>
    </div>
  );
}

function Input({ action }: { action: Action }) {
  if (action.kind === 'command') return <Code text={action.detail} language="bash" label="Command" />;
  return <Code text={action.detail} label="Input" />;
}

function Edit({ action, result }: { action: Action; result?: Result }) {
  return (
    <>
      <Place file={action.detail} line={result?.line} />
      {action.change ? <Diff file={action.detail} change={action.change} /> : <Text size="sm">change not recorded</Text>}
    </>
  );
}

function Output({ result }: { result?: Result }) {
  if (!result) return <Text size="sm">No result saved.</Text>;
  return (
    <>
      <Text size="sm" fw={600}>
        Result{result.shortened && ', shortened'}
      </Text>
      {result.text ? <Code text={result.text} label="Result" /> : <Text size="sm">Empty.</Text>}
    </>
  );
}

const titleOf = ({ kind, detail }: Action) => `${KINDS[kind] ?? 'Tool'}: ${detail.split('\n')[0].slice(0, 120)}`;

export const ToolCall = memo(function ToolCall({ action, result }: { action?: Action; result?: Result }) {
  const [open, setOpen] = useState(false);
  const inside = useId();
  return (
    <div className={classes.call}>
      <UnstyledButton
        className={classes.toggle}
        aria-expanded={open}
        aria-controls={inside}
        onClick={() => setOpen(!open)}
      >
        <span aria-hidden="true">{open ? '▾ ' : '▸ '}</span>
        {action ? titleOf(action) : 'Tool call not saved'}
        {result?.failed && <strong className={classes.failed}> (failed)</strong>}
      </UnstyledButton>
      <div id={inside} hidden={!open} className={classes.inside}>
        {open && (
          <>
            {action && (action.kind === 'edit' ? <Edit action={action} result={result} /> : <Input action={action} />)}
            <Output result={result} />
          </>
        )}
      </div>
    </div>
  );
});

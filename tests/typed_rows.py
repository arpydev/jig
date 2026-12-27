"""The transcript rows Claude Code writes for a prompt, and a developer typing one."""
import json
import os
import subprocess


def user_row(content, origin="human", source="typed", **more):
    row = {"type": "user", "message": {"role": "user", "content": content}, "promptSource": source, **more}
    if origin:
        row["origin"] = {"kind": origin}
    return row


def queued_row(prompt, origin="human", **more):
    attachment = {"type": "queued_command", "prompt": prompt, "origin": {"kind": origin}, **more}
    return {"type": "attachment", "attachment": attachment}


def add(transcript, *rows):
    os.makedirs(os.path.dirname(transcript), exist_ok=True)
    with open(transcript, "a") as f:
        f.writelines(json.dumps(row) + "\n" for row in rows)


def type_prompt(send, event, folder):
    """What happens when the developer types `event`'s prompt: the prompt hook, its row, then a tool call."""
    transcript = os.path.join(folder, "typed.jsonl")
    send(dict(event, transcript_path=transcript))
    add(transcript, user_row(event["prompt"]))
    who = {key: event[key] for key in ("session_id", "cwd") if key in event}
    send(dict(who, hook_event_name="PreToolUse", tool_name="Read", tool_input={}))


def type_into(argv, env, event, folder):
    """`type_prompt` through a hook's command line."""
    def send(payload):
        subprocess.run(argv, input=json.dumps(payload), env=env, capture_output=True, text=True, check=True)

    type_prompt(send, event, folder)

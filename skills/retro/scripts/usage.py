"""The token usage a transcript records: per message, and totalled by model. Imported by timing.py; not run on
its own.
"""
import rollout

KINDS = ("cache_read", "cache_write", "output")


def is_count(value):
    return isinstance(value, int) and not isinstance(value, bool)


def count_of(usage, key):
    return usage[key] if is_count(usage.get(key)) else 0


def read_usage(path):
    """{message id: usage} for the assistant messages in a transcript, in order. One message can span several
    lines that repeat its usage, so the last line wins; a line with no id is its own message, in this file only."""
    out = {}
    for number, entry in enumerate(rollout.records(path)):
        message = entry.get("message") if isinstance(entry, dict) else None
        usage = message.get("usage") if isinstance(message, dict) else None
        if entry.get("type") != "assistant" or not isinstance(usage, dict):
            continue
        read, write = count_of(usage, "cache_read_input_tokens"), count_of(usage, "cache_creation_input_tokens")
        uncached = count_of(usage, "input_tokens")
        out[message.get("id") or ("line", path, number)] = {
            "cache_read": read, "cache_write": write + uncached, "output": count_of(usage, "output_tokens"),
            "context": read + write + uncached, "model": message.get("model") or "unknown"}
    return out


def by_model(usages):
    """{model: its tokens by kind}, leaving out a model that used none."""
    out = {}
    for usage in usages:
        if any(usage[kind] for kind in KINDS):
            totals = out.setdefault(usage["model"], dict.fromkeys(KINDS, 0))
            for kind in KINDS:
                totals[kind] += usage[kind]
    return out

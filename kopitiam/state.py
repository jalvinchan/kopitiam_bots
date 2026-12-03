"""Chat history, saved state (state.json) and the long-term memory notes."""

import json
import logging
import os
import re
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

log = logging.getLogger("kopitiam")

NOTES_MAX_TOKENS = 1200  # thirty note lines; replies are capped lower by max_tokens in config.toml


def clock_12h(when):
    """'2:05 pm': the one clock format in prompts (a model misread '22:12' as '22 past 11')."""
    return f"{when.hour % 12 or 12}:{when:%M} {'am' if when.hour < 12 else 'pm'}"


def time_label(when):
    """'Sun 29 Nov 2:05 pm'"""
    return f"{when:%a} {when.day} {when:%b} {clock_12h(when)}"


def render_line(line):
    """'[Sun 29 Nov 2:05 pm] FakeName: text', or 'FakeName: text' for a line without time."""
    who, text, *when = line
    return f"[{when[0]}] {who}: {text}" if when else f"{who}: {text}"


def load_lines(lines):
    """Lines from state.json: [speaker, text] (old) or [speaker, text, time]."""
    return ([str(item) for item in line] for line in lines if len(line) in (2, 3))


class History:
    """Last `size` messages per chat, as [speaker, text, time]. `time` is a label like 'Sun 29 Nov 2:05 pm'.
    Lines saved before times existed have two items and show no time.

    A second buffer per chat holds every line since the last notes update, at most `buffer_max`
    (oldest dropped). It shares the line lists with `chats`, so a later speaker label change shows in both."""

    def __init__(self, size=30, max_line=500, buffer_max=200):
        self.size = size
        self.max_line = max_line
        self.buffer_max = buffer_max
        self.chats = {}
        self.buffers = {}

    def add(self, chat_id, speaker, text, when=None):
        """`when` is a datetime in the group's time zone; without it the line has no time."""
        lines = self.chats.setdefault(chat_id, deque(maxlen=self.size))
        line = [speaker, text[: self.max_line]] + ([time_label(when)] if when else [])
        lines.append(line)
        self.buffers.setdefault(chat_id, deque(maxlen=self.buffer_max)).append(line)
        return line  # callers may change the speaker label later

    def render(self, chat_id):
        return "\n".join(render_line(line) for line in self.chats.get(chat_id, ()))

    def render_buffer(self, chat_id):
        return "\n".join(render_line(line) for line in self.buffers.get(chat_id, ()))

    def clear_buffer(self, chat_id):
        self.buffers.pop(chat_id, None)


class Waiting(NamedTuple):
    """An opener no friend has answered yet."""

    at: datetime  # when it was posted
    poll_id: str = None  # for a poll opener


def save_state(path, history, members, notes=None, counts=None, waiting=None):
    """Write history, members, notes, message counts and unanswered openers to `path` via a temp file, so a crash cannot leave a half-written file."""
    state = {
        "history": {str(chat): list(lines) for chat, lines in history.chats.items()},
        "buffer": {str(chat): list(lines) for chat, lines in history.buffers.items()},
        "members": {str(chat): names for chat, names in members.items()},
        "notes": {str(chat): by_bot for chat, by_bot in (notes or {}).items()},
        "counts": {str(chat): n for chat, n in (counts or {}).items()},
        "waiting_openers": {str(chat): [w.at.isoformat(), w.poll_id] for chat, w in (waiting or {}).items()},
    }
    tmp = Path(f"{path}.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load_state(path, history, members, notes=None, counts=None, waiting=None):
    """Fill `history`, `members`, `notes`, `counts` and `waiting` from `path`. A missing or broken file leaves them empty."""
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
        loaded_history = {
            int(chat): deque(load_lines(lines), maxlen=history.size)
            for chat, lines in state["history"].items()
        }
        loaded_buffers = {
            int(chat): deque(load_lines(lines), maxlen=history.buffer_max)
            for chat, lines in state.get("buffer", {}).items()
        }
        loaded_members = {
            int(chat): {str(uid): str(name) for uid, name in names.items()}
            for chat, names in state["members"].items()
        }
        loaded_notes = {
            int(chat): {str(bot): [str(line) for line in lines] for bot, lines in by_bot.items()}
            for chat, by_bot in state.get("notes", {}).items()
        }
        loaded_counts = {int(chat): int(n) for chat, n in state.get("counts", {}).items()}
        loaded_waiting = {
            int(chat): Waiting(datetime.fromisoformat(at), None if poll_id is None else str(poll_id))
            for chat, (at, poll_id) in state.get("waiting_openers", {}).items()
        }
    except FileNotFoundError:
        log.warning("No %s yet: starting with empty history", Path(path).name)
        return
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        log.warning("Cannot read %s (%s): starting with empty history", Path(path).name, type(e).__name__)
        return
    history.chats.update(loaded_history)
    history.buffers.update(loaded_buffers)
    members.update(loaded_members)
    if notes is not None:
        notes.update(loaded_notes)
    if counts is not None:
        counts.update(loaded_counts)
    if waiting is not None:
        waiting.update(loaded_waiting)


def members_line(names):
    """'People in this group: Ali, Mei. <name rule>', or '' when nobody has spoken."""
    if not names:
        return ""
    return (
        f"People in this group: {', '.join(names.values())}. "
        "Call a human only by one of these names, or use no name. Never make up a name.\n"
    )


def parse_notes(text, max_lines, max_line=200):
    """Turn a model answer into at most `max_lines` short note lines (bullets and numbers removed)."""
    lines = (re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", "", raw).strip() for raw in text.splitlines())
    return [line[:max_line] for line in lines if line][:max_lines]


def notes_line(lines):
    """'What you remember about people:\n- ...\n', or '' when there are none."""
    return "What you remember about people:\n" + "".join(f"- {line}\n" for line in lines) if lines else ""


class MemoryMixin:
    """Relay methods for the long-term notes."""

    def maybe_update_notes(self, chat_id):
        if self.memory_on and self.counts[chat_id] % self.memory_every == 0:
            self.update_notes(chat_id)

    def update_notes(self, chat_id):
        """One LLM call per character: rewrite its notes from every chat line since the last update.
        Needs a free call for each. The buffer is cleared only if no character was skipped by the daily
        cap and at least one call succeeded; otherwise it is kept for the next update."""
        succeeded, skipped = 0, False
        for bot in self.bots:
            if self.budget.remaining(chat_id) < 1:
                skipped = True
                break
            self.budget.take_call(chat_id)
            old = self.notes.get(chat_id, {}).get(bot.id, [])
            prompt = (
                "Group chat since your last notes update (newest last):\n"
                f"{self.history.render_buffer(chat_id)}\n\n"
                f"{members_line(self.members.get(chat_id, {}))}"
                f"{notes_line(old) or 'You have no notes about people yet.' + chr(10)}\n"
                f"Update your notes about the human friends in this group, as {bot.name}. "
                f"Write at most {self.memory_max_lines} short lines, one fact per line, in your own voice. "
                "Use only facts that people said in the chat; never guess. "
                "End each NEW fact with the date it was said, taken from the chat line time, "
                "like: FakeName going to Atlantis (said 1 Jan). Keep the dates on the notes you keep. "
                "If a line has no time, write the fact without a date. "
                f"Drop old or unimportant notes to stay within {self.memory_max_lines} lines. "
                "Never note anything sensitive: health, home address, or money details. "
                "Reply with the note lines only."
            )
            try:
                lines = parse_notes(
                    self.complete(bot.model, self.system_prompt(bot), prompt, max_tokens=NOTES_MAX_TOKENS), self.memory_max_lines
                )
            except Exception as e:
                log.warning("%s notes error: %s", bot.name, type(e).__name__)
                continue
            succeeded += 1
            if lines:
                self.notes.setdefault(chat_id, {})[bot.id] = lines
                log.info("Chat %s | %s updated its notes (%d lines)", chat_id, bot.name, len(lines))
        if succeeded and not skipped:
            self.history.clear_buffer(chat_id)
        self.save()

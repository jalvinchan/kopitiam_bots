"""The characters: Bot, loading personas and events, and small helpers that shape one character's lines."""

import os
import random
import re
import sys
from dataclasses import dataclass

from .config import HERE


@dataclass
class Bot:
    id: str
    name: str
    model: str
    closed_line: str
    failed_line: str
    persona: str
    token: str
    aliases: tuple = ()
    username: str = ""
    bot_id: int = 0
    reaction_emojis: tuple = ()
    events: tuple = ()
    polls: bool = False
    ask_wait_lines: tuple = ()
    busy_line: str = "Wait lah, we already debating one thing!"
    refuse_line: str = "Aiyo, too tired to debate today. Next time lah."


def bot_by_id(bots, bot_id):
    """The character with this id (the fixed roles: kaypoh, auntie, ahlian), or the first one if there is none."""
    return next((b for b in bots if b.id == bot_id), bots[0])


def load_bots(config, default_model):
    shared = (HERE / "personas" / "_shared.md").read_text()
    bots = []
    for c in config["characters"]:
        events_file = HERE / "events" / f"{c['id']}.txt"
        events = tuple(l.strip() for l in events_file.read_text(encoding="utf-8").splitlines() if l.strip()) if events_file.exists() else ()
        token_var = f"TELEGRAM_TOKEN_{c['id'].upper()}"
        token = os.environ.get(token_var)
        if not token:
            sys.exit(f"Missing {token_var} in .env")
        persona = (HERE / "personas" / f"{c['id']}.md").read_text()
        bots.append(
            Bot(
                id=c["id"],
                name=c["name"],
                model=c.get("model", default_model),
                closed_line=c["closed_line"],
                failed_line=c["failed_line"],
                persona=shared + "\n\n" + persona,
                token=token,
                aliases=tuple(c.get("aliases", [c["name"]])),
                reaction_emojis=tuple(c.get("reaction_emojis", [])),
                events=events,
                polls=c.get("polls", False),
                ask_wait_lines=tuple(c.get("ask_wait_lines", [])),
                busy_line=c.get("busy_line", Bot.busy_line),
                refuse_line=c.get("refuse_line", Bot.refuse_line),
            )
        )
    return bots


def pick_event(events, day, name):
    """One event for this character on this local day (same all day), or ''."""
    if not events:
        return ""
    return random.Random(f"{day.isoformat()}-{name}").choice(list(events))


POLL_MARKER = re.compile(r"\[poll:([^\]]*)\]", re.IGNORECASE)


def parse_poll(text):
    """Split a reply into (text without poll markers, (question, options) or None).

    Marker: [poll: Question? | Option A | Option B]. It needs 2-4 options; a bad one is just stripped.
    """
    poll = None
    for m in POLL_MARKER.finditer(text):
        parts = [p.strip() for p in m.group(1).split("|")]
        question, options = parts[0], parts[1:]
        if poll is None and question and 2 <= len(options) <= 4 and all(options):
            poll = (question[:300], [o[:100] for o in options])
    return POLL_MARKER.sub("", text).strip(), poll


def clean_reply(text, name):
    """Strip a leading 'Name:' the model may add, and cap the length."""
    text = text.strip()
    text = re.sub(rf"^{re.escape(name)}\s*:\s*", "", text, flags=re.IGNORECASE)
    return text[:1000].strip()


def format_now(now, tz_name):
    """'Sat 28 Nov 2026, 10.22pm (Singapore)'; `now` is a datetime in that zone."""
    hour = now.hour % 12 or 12
    ampm = "am" if now.hour < 12 else "pm"
    place = tz_name.split("/")[-1].replace("_", " ")
    return f"{now:%a} {now.day} {now:%b %Y}, {hour}.{now:%M}{ampm} ({place})"


def reply_label(name, quoted, bots, max_quote=200):
    """Speaker label for a human line; adds the quoted message when it is a Telegram reply."""
    text = " ".join((quoted.get("text") or quoted.get("caption") or "").split())
    if not text:
        return name
    author = quoted.get("from") or {}
    bot = next((b for b in bots if b.bot_id == author.get("id")), None)
    who = bot.name if bot else author.get("first_name") or author.get("username") or "Someone"
    if len(text) > max_quote:
        text = text[:max_quote].rstrip() + "..."
    return f'{name} (replying to {who}: "{text}")'

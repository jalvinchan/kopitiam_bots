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
    rate_limit_line: str
    persona: str
    token: str
    aliases: tuple = ()
    username: str = ""
    bot_id: int = 0
    reaction_emojis: tuple = ()
    text_emojis: tuple = ()  # the only emoji this character may use inside a message
    events: tuple = ()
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
                rate_limit_line=c["rate_limit_line"],
                persona=shared + "\n\n" + persona,
                token=token,
                aliases=tuple(c.get("aliases", [c["name"]])),
                reaction_emojis=tuple(c.get("reaction_emojis", [])),
                text_emojis=tuple(c.get("text_emojis", [])),
                events=events,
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


def clean_reply(text, name):
    """Strip a leading 'Name:' the model may add, and cap the length."""
    text = text.strip()
    text = re.sub(rf"^{re.escape(name)}\s*:\s*", "", text, flags=re.IGNORECASE)
    return text[:1000].strip()


EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF]\uFE0F?")


def enforce_emoji(text, allowed):
    """Remove every emoji that is not in `allowed`, and keep only the first remaining one."""
    allowed = {e.replace("\uFE0F", "") for e in allowed}
    kept = []

    def decide(match):
        emoji = match.group().replace("\uFE0F", "")
        if emoji in allowed and not kept:
            kept.append(emoji)
            return match.group()
        return ""

    cleaned = EMOJI.sub(decide, text)
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


# (first hour, name) in order; the part of day for an hour is the last entry whose first hour has passed
DAY_PARTS = [(0, "late night"), (5, "morning"), (11, "lunchtime"), (13, "afternoon"), (18, "evening"), (21, "night")]


def part_of_day(now):
    """'morning', 'lunchtime', 'afternoon', 'evening', 'night' or 'late night' for the hour of `now`."""
    return [name for first_hour, name in DAY_PARTS if now.hour >= first_hour][-1]


def now_line(now):
    """'Now: Sunday 29 Nov, 1:05 pm (afternoon), Singapore time'. `now` is a datetime in the group's time zone.
    Goes in every LLM prompt. A 12-hour clock with am/pm, because a model misread '22:12' as '22 past 11'."""
    hour = now.hour % 12 or 12
    am_pm = "am" if now.hour < 12 else "pm"
    zone = getattr(now.tzinfo, "key", "")
    place = f", {zone.split('/')[-1].replace('_', ' ')} time" if zone else ""
    return f"Now: {now:%A} {now.day} {now:%b}, {hour}:{now:%M} {am_pm} ({part_of_day(now)}){place}"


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

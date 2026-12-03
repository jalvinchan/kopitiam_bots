"""Counts-only stats from Kopitiam logs: no names, ids or message text in the output.

Usage: python tools/log_stats.py <log file> [more log files, e.g. the rotated ones]
"""

import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

BOTS = {"Kaypoh", "Auntie", "Ah Lian"}
ANSWER_WINDOW = timedelta(minutes=30)  # an opener counts as answered when a friend does something within this time
REPLY_WINDOW = timedelta(minutes=10)

LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (.*)$")
CHAT = re.compile(r"^Chat (-?\d+) \| (.*)$")
MESSAGE = re.compile(r"^(.+?): (['\"])(.*)\2$")
NEWS = re.compile(r"/news(@\w+)?(\s|$)", re.IGNORECASE)
# Lines the relay writes about itself. Anchored before the first ':', so a message that quotes one is not counted.
EVENTS = [
    ("reaction", re.compile(r"^[^:]+ reacts ")),
    ("opener", re.compile(r"^[^:]+ starts a chat$")),
    ("poll opener", re.compile(r"^[^:]+ starts a chat with a poll$")),
    ("opener answered", re.compile(r"^opener answered$")),
    ("poll opener voted", re.compile(r"^opener poll voted$")),
    ("poll", re.compile(r"^[^:]+ poll: ")),
    ("debate", re.compile(r"^debate starts")),
    ("debate finished", re.compile(r"^debate finished$")),
    ("debate picker tap", re.compile(r"^[^:]+ taps the debate picker")),
    ("/ask", re.compile(r"^ask starts")),
    ("notes updated", re.compile(r"^[^:]+ updated its notes")),
]


@dataclass
class Group:
    humans: set = field(default_factory=set)  # only counted, never printed
    human: int = 0
    bot: int = 0
    per_bot: Counter = field(default_factory=Counter)
    events: Counter = field(default_factory=Counter)
    days: Counter = field(default_factory=Counter)
    hours: Counter = field(default_factory=Counter)
    openers: int = 0  # text and poll
    openers_answered: int = 0
    news: int = 0
    last_bot: datetime = None
    waiting_opener: datetime = None  # the last opener, while nothing has answered it

    def answer_opener(self, when):
        if self.waiting_opener and when - self.waiting_opener <= ANSWER_WINDOW:
            self.openers_answered += 1
        self.waiting_opener = None


@dataclass
class Totals:
    groups: dict = field(default_factory=dict)  # chat id -> Group, in order of first appearance
    reasons: Counter = field(default_factory=Counter)
    human_lengths: list = field(default_factory=list)
    bot_lengths: list = field(default_factory=list)
    human_after_bot: int = 0


def collect(lines):
    """Totals from log lines in any order."""
    totals = Totals()
    for line in sorted(lines):
        m = LINE.match(line)
        if not m:
            continue
        when, rest = datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S"), m[2]
        if rest.startswith("Reply decision:"):
            reason = re.search(r"\((.*)\)$", rest)
            totals.reasons[re.sub(r"\d+", "N", reason[1]) if reason else "?"] += 1
            continue
        chat = CHAT.match(rest)
        if chat:
            count_chat_line(totals, totals.groups.setdefault(chat[1], Group()), when, chat[2])
    return totals


def count_chat_line(totals, group, when, body):
    event = next((name for name, pattern in EVENTS if pattern.search(body)), None)
    if event == "opener answered":
        group.answer_opener(when)
        return
    if event:
        group.events[event] += 1
        if event in ("opener", "poll opener"):
            group.openers += 1
            group.waiting_opener = when
        return
    message = MESSAGE.match(body)
    if not message:
        return
    name, text = message[1], message[3]
    group.days[f"{when:%Y-%m-%d}"] += 1
    if name in BOTS:
        group.bot += 1
        group.per_bot[name] += 1
        group.last_bot = when
        totals.bot_lengths.append(len(text))
        return
    group.human += 1
    group.humans.add(name)
    group.hours[when.hour] += 1
    group.news += bool(NEWS.match(text))
    group.answer_opener(when)
    totals.human_lengths.append(len(text))
    if group.last_bot and when - group.last_bot < REPLY_WINDOW:
        totals.human_after_bot += 1


def average(values):
    return round(sum(values) / len(values)) if values else 0


def group_report(number, group):
    events = ", ".join(f"{name} {n}" for name, n in sorted(group.events.items())) or "none"
    return [
        f"## Group {number}",
        f"- Human messages: {group.human} from {len(group.humans)} different people",
        f"- Bot messages: {group.bot} (" + ", ".join(f"{b} {group.per_bot[b]}" for b in sorted(BOTS)) + ")",
        f"- Events: {events}",
        f"- Openers: {group.openers}, answered within 30 min: {group.openers_answered}",
        f"- Poll openers: {group.events['poll opener']}, voted: {group.events['poll opener voted']}",
        f"- /news uses: {group.news}",
        f"- Debates: {group.events['debate']} started, {group.events['debate finished']} finished",
        "- Messages per day: " + ", ".join(f"{d[5:]} {n}" for d, n in sorted(group.days.items())),
        "- Human messages by hour: " + ", ".join(f"{h:02d}h {n}" for h, n in sorted(group.hours.items())),
        "",
    ]


def report(totals):
    """The whole report as text. Groups are numbered; nothing in it names a person or a chat."""
    days = [day for group in totals.groups.values() for day in group.days]
    lines = ["# Kopitiam log stats (counts only; group and person names removed)", ""]
    lines += [f"Log span: {min(days)} to {max(days)}" if days else "No chat lines.", ""]
    for number, group in enumerate(totals.groups.values(), start=1):
        lines += group_report(number, group)
    human = len(totals.human_lengths)
    lines += [
        "## All groups",
        f"- Average length: human {average(totals.human_lengths)} chars, bot {average(totals.bot_lengths)} chars",
        f"- Human messages within 10 min after a bot message: {totals.human_after_bot} of {human}",
        "- Why bots replied (reason counts): " + ", ".join(f"{k} {v}" for k, v in totals.reasons.most_common()),
    ]
    return "\n".join(lines) + "\n"


def main(paths):
    lines = []
    for path in paths:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines += f.read().split("\n")  # not splitlines(): a name with U+2028 would forge a log line
    sys.stdout.write(report(collect(lines)))


if __name__ == "__main__":
    main(sys.argv[1:])

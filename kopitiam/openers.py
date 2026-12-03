"""Characters start chats: when an opener is due, what it asks for, and posting it."""

import logging
from datetime import time as dtime, timedelta

from .characters import part_of_day
from .llm import LENGTH_RULE
from .routing import run_chain

log = logging.getLogger("kopitiam")


def parse_active_hours(text):
    """'08:00-23:00' -> (time(8, 0), time(23, 0))."""
    start, end = (dtime.fromisoformat(part.strip()) for part in text.split("-"))
    return start, end


def should_open(now, last_activity, quiet_hours, active_hours, opened_today, max_per_day):
    """True if a group has been quiet long enough, it is daytime, and the daily limit is not reached."""
    start, end = active_hours
    return (
        opened_today < max_per_day
        and start <= now.time() < end
        and now - last_activity >= timedelta(hours=quiet_hours)
    )


def opener_instruction(now):
    """Instruction for a character who starts a chat; hints at what fits the time of day."""
    part = part_of_day(now)
    if now.weekday() == 4 and now.hour >= 18:
        fit = "It is Friday night: weekend plans or going out fit."
    elif part == "morning":
        fit = "It is morning: a morning greeting fits."
    elif part == "lunchtime":
        fit = "It is lunchtime: lunch or lunch gossip fits."
    elif part == "afternoon":
        fit = "It is afternoon: a tea-time or after-lunch chat fits."
    else:
        fit = "It is evening: dinner or end-of-day chat fits."
    return f"The chat has been quiet; start a conversation. {fit} Speak to the whole group, not to one person. {LENGTH_RULE}"


class OpenerMixin:
    """Relay methods for openers. The relay's timer calls maybe_open every minute."""

    def note_human_activity(self, chat_id):
        """A friend did something in this group: it is not quiet."""
        self.last_activity[chat_id] = self.now()

    def maybe_open(self, chat_id):
        with self.lock:
            now = self.now()
            if not should_open(
                now, self.last_activity[chat_id], self.quiet_hours, self.active_hours,
                self.opener_counts.get(chat_id), self.openers_per_day,
            ) or self.budget.remaining(chat_id) < 1:
                return
            self.opener_counts.add(chat_id)
            self.last_activity[chat_id] = now  # spaces out tries if the call fails
            turn = self.next_opener.get(chat_id, 0)
            self.next_opener[chat_id] = turn + 1
            bot = self.bots[turn % len(self.bots)]
            log.info("Chat %s | %s starts a chat", chat_id, bot.name)
            instructions = [opener_instruction(now)]  # only the first speaker opens; chained replies are normal
            run_chain([bot], self.bots, lambda b: self.reply(b, chat_id, instructions.pop() if instructions else None), self.max_chain)

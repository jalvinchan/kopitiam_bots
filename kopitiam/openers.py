"""Characters start chats: when an opener is due, what it asks for, and posting it."""

import logging
from datetime import time as dtime, timedelta

from .characters import part_of_day
from .llm import LENGTH_RULE
from .routing import run_chain

log = logging.getLogger("kopitiam")


LATEST_END = dtime(23, 59)


def parse_active_hours(text):
    """'08:00-23:00' -> (time(8, 0), time(23, 0)). A window stays inside one day and ends at 23:59 at the latest."""
    start, end = (dtime.fromisoformat(part.strip()) for part in text.split("-"))
    if not start < end <= LATEST_END:
        raise ValueError(f"opener hours must be 'HH:MM-HH:MM', start before end, end 23:59 at the latest: {text!r}")
    return start, end


def should_open(now, last_activity, quiet_hours, active_hours, opened_today, max_per_day):
    """True if a group has been quiet long enough, it is daytime, and the daily limit is not reached."""
    start, end = active_hours
    return (
        opened_today < max_per_day
        and start <= now.time() < end
        and now - last_activity >= timedelta(hours=quiet_hours)
    )


# The notes about the friends are already in every request.
FRIENDS_HINT = (
    "Better still, if you remember something about a friend (a plan, an interest, something coming up), "
    "pick that up instead, in a friendly way. Never reuse a tease or remark about them."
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
    return (
        f"The chat has been quiet; start a conversation. {fit} {FRIENDS_HINT} "
        f"Speak to the whole group, so that anyone can answer. {LENGTH_RULE}"
    )


class OpenerMixin:
    """Relay methods for openers. The relay's timer calls maybe_open every minute."""

    def note_human_activity(self, chat_id, sent_at=None):
        """A friend did something in this group: it is not quiet, and an opener waiting there is answered.
        `sent_at` (the Telegram send time; None = just now): a message sent before the opener does not answer it."""
        self.last_activity[chat_id] = self.now()
        opened = self.waiting_openers.get(chat_id)
        if opened and (sent_at is None or sent_at >= opened.replace(microsecond=0)):  # Telegram times are whole seconds
            del self.waiting_openers[chat_id]
            log.info("Chat %s | opener answered", chat_id)

    def maybe_open(self, chat_id):
        with self.lock:
            now = self.now()
            if chat_id in self.waiting_openers:  # nobody answered the last opener: wait for a friend
                return
            if not should_open(
                now, self.last_activity[chat_id], self.quiet_hours, self.group_hours.get(chat_id, self.active_hours),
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

            def respond(speaker):
                if not instructions:
                    return self.reply(speaker, chat_id)
                text = self.reply(speaker, chat_id, instructions.pop())
                if text:
                    self.waiting_openers[chat_id] = self.now()
                return text

            run_chain([bot], self.bots, respond, self.max_chain)

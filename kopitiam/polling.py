"""Polls Telegram for one character, and logs a network outage once at its start and once at its end."""

import logging
import time

from .telegram import TelegramError

log = logging.getLogger("kopitiam")

POLL_RETRY_S = 5


def duration_text(seconds):
    """'45 s', '3 min 5 s' or '2 h 10 min'."""
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min {seconds} s" if minutes else f"{seconds} s"


class Outage:
    """Since when one bot's polling has been failing. `now` is in seconds, wall clock (a sleeping laptop counts)."""

    def __init__(self):
        self.since = None

    def failed(self, now):
        """True for the first failure of an outage."""
        if self.since is not None:
            return False
        self.since = now
        return True

    def recovered(self, now):
        """The length of the outage in seconds when this success ends one, else None."""
        if self.since is None:
            return None
        length, self.since = now - self.since, None
        return length


class PollMixin:
    """Relay methods that fetch updates."""

    def poll(self, bot):
        offset, outage = None, Outage()
        while True:
            offset = self.poll_once(bot, offset, outage)

    def poll_once(self, bot, offset, outage):
        """One getUpdates call and its updates. Returns the next offset. Keeps going whatever happens; never logs URLs."""
        try:
            params = {"timeout": 30, "allowed_updates": ["message", "callback_query", "poll_answer"]}
            if offset is not None:
                params["offset"] = offset
            updates = self.api[bot.id].call("getUpdates", **params)
        except Exception as e:
            if outage.failed(time.time()):
                detail = e if isinstance(e, TelegramError) else ""  # httpx text can hold the token
                log.warning("%s polling fails, trying every %s s: %s %s", bot.name, POLL_RETRY_S, type(e).__name__, detail)
            time.sleep(POLL_RETRY_S)
            return offset
        length = outage.recovered(time.time())
        if length is not None:
            log.info("%s polling works again after %s", bot.name, duration_text(length))
        for update in updates:
            offset = update["update_id"] + 1
            try:
                self.handle_update(update, bot)
            except Exception as e:
                log.warning("%s update error: %s %s", bot.name, type(e).__name__, e if isinstance(e, TelegramError) else "")
        return offset

"""Who replies: names and mentions, jump-in, reply chains, openers, daily counters and call caps."""

import logging
import re
from dataclasses import dataclass
from datetime import datetime, time as dtime, timedelta

from .characters import part_of_day
from .llm import LENGTH_RULE

log = logging.getLogger("kopitiam")


def mentions(text, username):
    """True if text contains @username (case-insensitive, whole name)."""
    if not username:
        return False
    return re.search(rf"@{re.escape(username)}\b", text, re.IGNORECASE) is not None


def is_named(text, bot):
    """True if text tags the bot (@username) or names it in plain text (any alias, whole word)."""
    if mentions(text, bot.username):
        return True
    return has_word(text, bot.aliases)


def is_command(text):
    """True for a '/command' message, with or without '@botname' ('/ask hi', '/news@kaypoh_bot')."""
    return re.match(r"/\w+(@\w+)?(\s|$)", text.strip()) is not None


def has_word(text, words):
    """True if text contains any word or phrase (case-insensitive, whole word).

    "yall" also matches y'all (straight or curly apostrophe).
    """
    for word in words:
        if word.lower() == "yall":
            pattern = "y['\u2019]?all"
        else:
            pattern = r"\s+".join(re.escape(part) for part in word.split())
        if re.search(rf"(?<!\w){pattern}(?!\w)", text, re.IGNORECASE):
            return True
    return False


def name_position(text, bot):
    """Index in text where the bot is first named (@username or an alias), or None."""
    spots = []
    if bot.username:
        m = re.search(rf"@{re.escape(bot.username)}\b", text, re.IGNORECASE)
        if m:
            spots.append(m.start())
    for alias in bot.aliases:
        pattern = r"\s+".join(re.escape(part) for part in alias.split())
        m = re.search(rf"(?<!\w){pattern}(?!\w)", text, re.IGNORECASE)
        if m:
            spots.append(m.start())
    return min(spots) if spots else None


@dataclass
class Decision:
    bots: list  # who answers, in order
    kind: str  # "named", "group", "reply", "jump" or "none"


def decide_responders(text, reply_to_bot_id, bots, chance, rng, group_aliases=(), avoid=None):
    """Who answers a human message. The first rule that fits decides, so a message gets one clear set of answerers:

    1. Names (or @tags) one or more characters: only those, in the order named.
    2. A group word ("all", "yall"): every character, in random order.
    3. A Telegram reply to a character: only that character.
    4. Otherwise one random character with probability `chance`, never the one in `avoid` (the last one to jump in).

    Only human messages come here, so bot lines never ping the group."""
    named = sorted(((name_position(text, b), i, b) for i, b in enumerate(bots) if is_named(text, b)), key=lambda t: t[:2])
    if named:
        return Decision([b for _, _, b in named], "named")
    if has_word(text, group_aliases):
        return Decision(rng.sample(list(bots), len(bots)), "group")
    replied_to = [b for b in bots if reply_to_bot_id is not None and b.bot_id == reply_to_bot_id]
    if replied_to:
        return Decision(replied_to, "reply")
    candidates = [b for b in bots if avoid is None or b.id != avoid] or list(bots)
    if candidates and rng.random() < chance:
        return Decision([rng.choice(candidates)], "jump")
    return Decision([], "none")


def reply_reason(text, reply_to_bot_id, bot, group_aliases=()):
    """Why a bot answers a human message: mention, name, all, reply-to or jump-in."""
    if mentions(text, bot.username):
        return "mention"
    if is_named(text, bot):
        return "name"
    if has_word(text, group_aliases):
        return "all"
    if reply_to_bot_id is not None and bot.bot_id == reply_to_bot_id:
        return "reply-to"
    return "jump-in"


def pick_reaction(bots, chance, rng):
    """(bot, emoji) for a random character to react with, or None. No LLM call."""
    if rng.random() >= chance:
        return None
    candidates = [b for b in bots if b.reaction_emojis]
    if not candidates:
        return None
    bot = rng.choice(candidates)
    return bot, rng.choice(bot.reaction_emojis)


class DailyCounter:
    """Counts per key that start again each local day. `now` returns a datetime."""

    def __init__(self, now=datetime.now):
        self.now = now
        self.counts = {}  # key -> (day, count)

    def get(self, key):
        day, count = self.counts.get(key, (None, 0))
        return count if day == self.now().date() else 0

    def add(self, key):
        self.counts[key] = (self.now().date(), self.get(key) + 1)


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


def message_key(msg):
    """Identity of a human message that is the same for every bot's poller.

    Not message_id: in the live group each bot received a different message_id for the
    same message, so (chat_id, message_id) never matched (log showed one message 3 times).
    """
    return (msg["chat"]["id"], (msg.get("from") or {}).get("id"), msg.get("date"), msg["text"])


def chain_targets(reply_text, speaker, bots, slots_left, skip=()):
    """Other bots named or tagged in a bot reply, limited to the chain slots left. `skip` are bots that
    already answered this human message."""
    if slots_left <= 0:
        return []
    found = [b for b in bots if b is not speaker and b not in skip and is_named(reply_text, b)]
    return found[:slots_left]


def run_chain(direct, bots, respond, max_chain):
    """Run replies for a human message. `respond(bot)` returns reply text or None.

    Replies to the human do not count toward the cap. Replies triggered by a bot
    message ("chained") are capped at `max_chain` per human message. A bot answers a message once.
    """
    pending = [(b, False) for b in direct]
    replied = []
    chained = 0
    while pending:
        bot, is_chained = pending.pop(0)
        if is_chained:
            chained += 1
            log.info("Reply decision: %s replies (chain)", bot.name)
        reply = respond(bot)
        replied.append(bot)
        if reply is None:
            continue
        queued_chained = sum(1 for _, c in pending if c)
        slots_left = max_chain - chained - queued_chained
        already_pending = {id(b) for b, _ in pending}
        for target in chain_targets(reply, bot, bots, slots_left, skip=replied):
            if id(target) not in already_pending:
                pending.append((target, True))


class Budget:
    """Per-day API call cap for each group chat, and per-user rate limit. `now` returns a local datetime."""

    def __init__(self, daily_cap, per_user_per_min, now=datetime.now):
        self.daily_cap = daily_cap
        self.per_user_per_min = per_user_per_min
        self.now = now
        self.day = now().date()
        self.calls = {}  # chat_id -> calls made today
        self.user_times = {}

    def _roll_day(self):
        today = self.now().date()
        if today != self.day:
            self.day = today
            self.calls = {}

    def allow_user(self, user_id):
        """Record a human message; False if the user is over the per-minute limit."""
        stamp = self.now().timestamp()
        recent = [t for t in self.user_times.get(user_id, []) if stamp - t < 60]
        if len(recent) >= self.per_user_per_min:
            self.user_times[user_id] = recent
            return False
        recent.append(stamp)
        self.user_times[user_id] = recent
        return True

    def remaining(self, chat_id):
        """API calls left today for this chat."""
        self._roll_day()
        return max(0, self.daily_cap - self.calls.get(chat_id, 0))

    def is_closed(self, chat_id):
        """True when this chat has used its daily calls."""
        return self.remaining(chat_id) < 1

    def take_call(self, chat_id):
        """Ask to make one API call for this chat: 'ok', or 'closed' (the daily cap is reached)."""
        self._roll_day()
        if self.calls.get(chat_id, 0) < self.daily_cap:
            self.calls[chat_id] = self.calls.get(chat_id, 0) + 1
            return "ok"
        return "closed"


class ClosedNotices:
    """Rate limit for a character's closed line: one per chat per `minutes`; between those the bot reacts instead."""

    def __init__(self, minutes=30):
        self.window = timedelta(minutes=minutes)
        self.last = {}  # (chat_id, bot id) -> when the closed line was last said

    def due(self, chat_id, bot_id, now):
        """True (and records it) if this character may say its closed line now."""
        said = self.last.get((chat_id, bot_id))
        if said is not None and now - said < self.window:
            return False
        self.last[(chat_id, bot_id)] = now
        return True

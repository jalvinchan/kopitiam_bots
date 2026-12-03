"""Characters start chats: when an opener is due, what it asks for, and posting it."""

import logging
from datetime import time as dtime, timedelta

from .characters import part_of_day
from .config import HERE
from .llm import LENGTH_RULE
from .picker import parse_topics
from .state import Waiting
from .telegram import TelegramError

log = logging.getLogger("kopitiam")

POLL_QUESTIONS_PATH = HERE / "topics" / "opener_polls.txt"
MAX_POLL_OPTIONS = 10


def load_poll_questions(path=POLL_QUESTIONS_PATH):
    """The "who is more likely to..." questions, or none (every opener is then text) if the file is missing."""
    try:
        return parse_topics(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        log.warning("No %s: openers have no polls", path.name)
        return []


def poll_options(members, rng):
    """The friends' names as poll options, at most MAX_POLL_OPTIONS; None with fewer than two names."""
    names = list(dict.fromkeys(members.values()))
    if len(names) < 2:
        return None
    return rng.sample(names, MAX_POLL_OPTIONS) if len(names) > MAX_POLL_OPTIONS else names


def is_in_group(member):
    """True if a getChatMember answer is for someone who is in the group now."""
    status = member.get("status")
    return status in ("creator", "administrator", "member") or (status == "restricted" and bool(member.get("is_member")))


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
    "pick that up instead, in a friendly way. Never reuse a tease or remark about them. "
    "Never raise anything private or upsetting about a friend (break-up, job, health, family)."
)

# The chat above can end with another character's opener or poll that no friend wrote about. Without this the
# model answers it, and the characters talk among themselves.
OWN_TOPIC_RULE = (
    "Open a topic of your own, for the human friends. Do not answer, comment on or continue anything another "
    "character wrote above, also not their question, opener or poll, and do not name another character."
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
        f"The chat has been quiet; start a conversation. {fit} {FRIENDS_HINT} {OWN_TOPIC_RULE} "
        f"Speak to the whole group, so that anyone can answer. {LENGTH_RULE}"
    )


class OpenerMixin:
    """Relay methods for openers. The relay's timer calls maybe_open every minute."""

    def present_members(self, bot, chat_id):
        """{user id: name} of the known friends Telegram says are in the group now. A friend who is gone is
        forgotten (also one who left before this check existed). One Telegram cannot tell about is only left out."""
        present = {}
        for user_id, name in list(self.members.get(chat_id, {}).items()):
            try:
                member = self.api[bot.id].call("getChatMember", chat_id=chat_id, user_id=int(user_id))
            except TelegramError as e:
                log.warning("Cannot check a group member: %s", e)
                continue
            except Exception as e:  # the network is down: do not try the others
                log.warning("Cannot check the group members: %s", type(e).__name__)
                return {}
            if is_in_group(member):
                present[user_id] = name
            else:
                del self.members[chat_id][user_id]
                self.save()
        return present

    def plan_opener_poll(self, bot, chat_id):
        """(question, options) when this opener is a poll instead of text, else None."""
        if not self.opener_questions or len(self.members.get(chat_id, {})) < 2 or self.rng.random() >= self.opener_poll_chance:
            return None
        options = poll_options(self.present_members(bot, chat_id), self.rng)
        if not options:
            return None
        asked = self.asked_questions.setdefault(chat_id, set())
        fresh = [q for q in self.opener_questions if q not in asked]
        if not fresh:  # all used: start again
            asked.clear()
            fresh = self.opener_questions
        return self.rng.choice(fresh), options

    def open_with_poll(self, bot, chat_id, question, options):
        sent = self.send_poll(bot, chat_id, question, options)
        if not sent:
            return
        log.info("Chat %s | %s starts a chat with a poll", chat_id, bot.name)  # only once sent: log_stats counts it
        self.asked_questions[chat_id].add(question)
        poll_id = sent["poll"]["id"]
        self.waiting_openers[chat_id] = Waiting(self.now(), poll_id)
        self.opener_polls[poll_id] = chat_id
        self.history.add(chat_id, bot.name, f"(poll) {question}", self.now())
        self.save()

    def open_with_text(self, bot, chat_id, now):
        # No other character follows on, even if named: the room is left to the friends.
        if self.reply(bot, chat_id, opener_instruction(now)):  # None: nothing was posted
            log.info("Chat %s | %s starts a chat", chat_id, bot.name)  # only once sent: log_stats counts it
            self.waiting_openers[chat_id] = Waiting(self.now())
            self.save()

    def handle_poll_answer(self, answer):
        """A vote. Only the first vote on each opener poll counts (a retracted vote has no options). It is activity,
        and it answers that poll's opener only: never a newer one."""
        with self.lock:
            if not answer.get("option_ids"):
                return
            poll_id = answer.get("poll_id")
            chat_id = self.opener_polls.pop(poll_id, None)
            if chat_id is None:
                return
            log.info("Chat %s | opener poll voted", chat_id)
            waiting = self.waiting_openers.get(chat_id)
            if waiting and waiting.poll_id == poll_id:
                self.note_human_activity(chat_id)
            else:
                self.last_activity[chat_id] = self.now()

    def note_human_activity(self, chat_id, sent_at=None):
        """A friend did something in this group: it is not quiet, and an opener waiting there is answered.
        `sent_at` (the Telegram send time; None = just now): a message sent before the opener does not answer it."""
        self.last_activity[chat_id] = self.now()
        waiting = self.waiting_openers.get(chat_id)
        if waiting and (sent_at is None or sent_at >= waiting.at.replace(microsecond=0)):  # Telegram times are whole seconds
            del self.waiting_openers[chat_id]
            self.save()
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
            poll = self.plan_opener_poll(bot, chat_id)
            if poll:
                self.open_with_poll(bot, chat_id, *poll)
            else:
                self.open_with_text(bot, chat_id, now)

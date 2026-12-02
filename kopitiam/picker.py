"""The /debate topic picker: its texts, topic choice and state machine. No I/O."""

from dataclasses import dataclass
from datetime import datetime, timedelta

PICKER_PROMPT = "Debate what? Pick one, or tap ✍️ for your own 👇"
OWN_LABEL = "✍️ My own topic"
OWN_PROMPT = "What topic? Reply here 👇"
OWN_PROMPT_MENTION = "What topic?"  # the part of OWN_PROMPT that carries the text mention
CLOSED_TEXT = "This one closed, send /debate again"
BUSY_TEXT = "A debate is already on"

PICKER_LIFE = timedelta(minutes=10)
SUGGESTIONS = 3
DATA_PREFIX = "debate:"
OWN_DATA = DATA_PREFIX + "own"

OPEN, TYPING, USED = "open", "typing", "used"


def typing_text(name):
    return f"{name} is giving a topic…"


def picked_text(topic, name):
    return f"Topic: {topic} (picked by {name})"


def parse_topics(text):
    """One topic per line; blank lines are skipped."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def choose_topics(topics, last, rng):
    """Up to SUGGESTIONS random topics, never `last` (the chat's last debate topic, or None)."""
    pool = [t for t in topics if t.casefold() != (last or "").casefold()]
    return rng.sample(pool, min(SUGGESTIONS, len(pool)))


def keyboard(topics):
    """The inline keyboard, one button per row."""
    buttons = [(topic, f"{DATA_PREFIX}{i}") for i, topic in enumerate(topics)] + [(OWN_LABEL, OWN_DATA)]
    return {"inline_keyboard": [[{"text": label, "callback_data": data}] for label, data in buttons]}


def reply_box(user, mention):
    """sendMessage extras that open the reply box for one person: Telegram does that only for a mentioned user.
    `mention` is the start of the message text, which carries the mention."""
    entity = {"type": "text_mention", "offset": 0, "length": len(mention), "user": user}
    return {"entities": [entity], "reply_markup": {"force_reply": True, "selective": True}}


@dataclass
class Picker:
    chat_id: int
    message_id: int  # as the host bot sees it (other bots may see another id)
    topics: list
    since: datetime  # the 10 minutes count from here: sent, or the tap on "My own topic"
    state: str = OPEN
    typist_id: int = 0  # user id of who tapped "My own topic": only their reply is a topic
    prompt_sent_at: int = 0  # Telegram date of the "What topic?" message

    def expired(self, now):
        return now - self.since >= PICKER_LIFE


@dataclass
class Tap:
    kind: str  # "topic", "own", "busy", "closed" or "ignore"
    picker: Picker = None
    topic: str = ""


class PickerBook:
    """The pickers of all chats, in memory only."""

    def __init__(self):
        self.pickers = {}  # (chat id, message id) -> Picker
        self.held = {}  # message key -> {bot id: message id}: copies that wait for the host's copy
        self.held_since = {}  # message key -> when its first copy was held

    def hold(self, key, bot_id, message_id, now):
        self.held.setdefault(key, {})[bot_id] = message_id
        self.held_since.setdefault(key, now)

    def release(self, key):
        """The held copies of this message, {bot id: message id}, now no longer held."""
        self.held_since.pop(key, None)
        return self.held.pop(key, {})

    def add(self, picker):
        self.pickers[picker.chat_id, picker.message_id] = picker

    def tap(self, chat_id, message_id, data, user_id, debating, now):
        """What a button tap means; moves the picker to its next state."""
        picker = self.pickers.get((chat_id, message_id))
        if picker is None or picker.expired(now):
            return Tap("closed")
        if picker.state != OPEN:
            return Tap("ignore")
        choices = {f"{DATA_PREFIX}{i}": topic for i, topic in enumerate(picker.topics)}
        if data != OWN_DATA and data not in choices:
            return Tap("ignore")
        if debating:
            return Tap("busy")
        if data == OWN_DATA:
            picker.state, picker.typist_id, picker.since = TYPING, user_id, now
            return Tap("own", picker)
        picker.state = USED
        return Tap("topic", picker, choices[data])

    def awaits_topic(self, chat_id, user_id, now):
        """True while a live picker waits for this user's typed topic."""
        return any(
            p.chat_id == chat_id and p.typist_id == user_id and p.state == TYPING and not p.expired(now)
            for p in self.pickers.values()
        )

    def find_reply(self, chat_id, user_id, quoted, host_id, now):
        """The live picker that this user's reply to `quoted` answers, or None. `quoted` is Telegram's reply_to_message:
        the host bot's "What topic?" message (a reply to the picker itself is normal chat), found by its date
        and text, because its id can differ between bots."""
        if (quoted.get("from") or {}).get("id") != host_id:
            return None
        seen = (quoted.get("date"), quoted.get("text"))
        for p in self.pickers.values():
            if p.chat_id != chat_id or p.typist_id != user_id or p.state != TYPING or p.expired(now):
                continue
            if seen == (p.prompt_sent_at, OWN_PROMPT):
                return p
        return None

    def close_chat(self, chat_id):
        """Drop the chat's unused pickers (a debate started). Returns them: their message needs the closed text."""
        return self.drop(lambda p: p.chat_id == chat_id and p.state != USED)

    def expire(self, now):
        """Drop old pickers and held copies whose host copy never came.
        Returns the unused pickers (open or waiting for text): their message needs the closed text."""
        for key in [key for key, since in self.held_since.items() if now - since >= PICKER_LIFE]:
            self.release(key)
        return [p for p in self.drop(lambda p: p.expired(now)) if p.state != USED]

    def drop(self, matches):
        keys = [key for key, p in self.pickers.items() if matches(p)]
        return [self.pickers.pop(key) for key in keys]

"""Telegram side of the /debate topic picker: posts it, answers taps and replies, and closes old ones."""

import logging

from .config import HERE
from .debate import clean_topic, is_topic
from .picker import (
    BUSY_TEXT, CLOSED_TEXT, OWN_PROMPT, OWN_PROMPT_MENTION, PICKER_PROMPT, USED, Picker, choose_topics,
    keyboard, parse_topics, picked_text, reply_box, typing_text,
)
from .telegram import TelegramError

log = logging.getLogger("kopitiam")

TOPICS_PATH = HERE / "topics" / "debate.txt"


def load_topics(path=TOPICS_PATH):
    """The suggested topics, or none (the picker then has only "My own topic") if the file is missing."""
    try:
        return parse_topics(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        log.warning("No %s: the debate picker suggests no topics", path.name)
        return []


class PickerMixin:
    """Relay methods for the picker and for typed replies. The picker's host is Auntie. All are called with the lock held, except handle_callback."""

    def send_picker(self, chat_id):
        topics = choose_topics(self.debate_topics, self.last_topic.get(chat_id), self.rng)
        sent = self.post_with_extras(self.auntie, chat_id, PICKER_PROMPT, reply_markup=keyboard(topics))
        if sent:
            self.pickers.add(Picker(chat_id, sent["message_id"], topics, self.now()))

    def handle_callback(self, query, poller=None):
        """A button tap. Every tap gets an answer; only the bot that sent the picker receives it."""
        host = poller or self.auntie
        message = query.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id not in self.allowed or not self.debate_on:
            self.answer_tap(host, query["id"])
            return
        user = query.get("from") or {}
        name = user.get("first_name") or user.get("username") or "Someone"
        with self.lock:
            tap = self.pickers.tap(
                chat_id, message.get("message_id"), query.get("data"), user.get("id"), chat_id in self.debating, self.now()
            )
            log.info("Chat %s | %s taps the debate picker: %s", chat_id, name, tap.kind)
            self.answer_tap(host, query["id"], {"closed": CLOSED_TEXT, "busy": BUSY_TEXT}.get(tap.kind))
            if tap.kind == "topic":
                self.edit_picker(tap.picker, picked_text(tap.topic, name))
                self.start_debate(chat_id, tap.topic)
            elif tap.kind == "own":
                self.ask_for_topic(tap.picker, user, name)

    def ask_for_topic(self, picker, user, name):
        """Opens the reply box for the person who tapped."""
        self.edit_picker(picker, typing_text(name))
        sent = self.post_with_extras(self.auntie, picker.chat_id, OWN_PROMPT, **reply_box(user, OWN_PROMPT_MENTION))
        if sent:
            picker.prompt_sent_at = sent["date"]

    def hold_for_host(self, key, chat_id, user_id, msg, poller):
        """Telegram shows only the host's bot that a message replies to the host. While a typed reply of this user
        is awaited (a topic by Auntie, an /ask question by Kaypoh), a copy without reply info may be that reply:
        keep its message id, wait for the host's copy and return True, so that the reply never goes to normal chat.
        With two hosts waiting, the copy is handled once both have delivered theirs."""
        if poller is None or msg.get("reply_to_message"):
            return False
        now = self.now()
        hosts = set()
        if self.pickers.awaits_topic(chat_id, user_id, now):
            hosts.add(self.auntie.id)
        if self.ask_boxes.awaits(chat_id, user_id, now):
            hosts.add(self.kaypoh.id)
        if not hosts - {poller.id} - set(self.pickers.held.get(key, {})):
            return False
        self.pickers.held.setdefault(key, {})[poller.id] = msg["message_id"]
        return True

    def reply_as_typed(self, chat_id, user, name, quoted, text):
        """True when this reply answered one of the user's reply boxes: it is then no chat message."""
        return (self.reply_as_topic(chat_id, user.get("id"), name, quoted, text)
                or self.reply_as_question(chat_id, user, quoted, text))

    def reply_as_topic(self, chat_id, user_id, name, quoted, text):
        """If this reply answers the user's own live picker, it is the topic: start the debate and return True.
        A reply that is no topic is normal chat, and the picker keeps waiting."""
        if not self.debate_on:
            return False
        picker = self.pickers.find_reply(chat_id, user_id, quoted, self.auntie.bot_id, self.now())
        topic = clean_topic(text)
        if picker is None or not is_topic(topic):
            return False
        picker.state = USED
        self.edit_picker(picker, picked_text(topic, name))
        self.start_debate(chat_id, topic)
        return True

    def close_other_pickers(self, chat_id):
        """A debate started: the chat's unused pickers close. The one that started it is used already."""
        for picker in self.pickers.close_chat(chat_id):
            self.edit_picker(picker, CLOSED_TEXT)

    def close_expired_pickers(self):
        """From the timer: nobody picked or typed a topic in time. The edit also removes any buttons.
        Old /ask boxes are dropped too; their message stays as it is."""
        with self.lock:
            self.ask_boxes.expire(self.now())
            for picker in self.pickers.expire(self.now()):
                self.edit_picker(picker, CLOSED_TEXT)

    # -- Telegram calls -----------------------------------------------------

    def post_with_extras(self, bot, chat_id, text, **params):
        """Send a message with extras and keep it in the history. Returns Telegram's message, or None."""
        log.info("Chat %s | %s: %r", chat_id, bot.name, text)
        sent = self.call_picker(bot, "sendMessage", chat_id=chat_id, text=text, **params)
        if sent:
            self.history.add(chat_id, bot.name, text, self.now())
            self.save()
        return sent

    def edit_picker(self, picker, text):
        """New text and no buttons (an edit without reply_markup removes them)."""
        self.call_picker(self.auntie, "editMessageText", chat_id=picker.chat_id, message_id=picker.message_id, text=text)

    def answer_tap(self, bot, query_id, popup=None):
        params = {"text": popup} if popup else {}
        self.call_picker(bot, "answerCallbackQuery", callback_query_id=query_id, **params)

    def call_picker(self, bot, method, **params):
        try:
            return self.api[bot.id].call(method, **params)
        except Exception as e:
            detail = e if isinstance(e, TelegramError) else ""  # httpx text can hold the token
            log.warning("%s %s error: %s %s", bot.name, method, type(e).__name__, detail)
            return None

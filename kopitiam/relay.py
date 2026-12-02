"""The Relay: polls Telegram for each character, decides who replies, and sends the replies."""

import logging
import random
import threading
import time
from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from .characters import bot_by_id, reply_label
from .ask import AskMixin, parse_ask, run_claude
from .ask_box import AskBoxes
from .debate import DebateMixin, parse_debate
from .menu import MenuMixin
from .news import NewsMixin, parse_news
from .config import STATE_PATH
from .llm import LlmMixin, NetworkError
from .picker import PickerBook
from .picker_relay import PickerMixin, load_topics
from .routing import (
    Budget, ClosedNotices, DailyCounter, message_key, opener_instruction, parse_active_hours,
    decide_responders, is_command, pick_reaction, reply_reason, run_chain, should_open,
)
from .state import History, MemoryMixin, load_state, save_state
from .telegram import TelegramError

log = logging.getLogger("kopitiam")

SLEEP_EMOJI = "😴"  # reaction in place of a closed line when one was said recently


class Relay(AskMixin, NewsMixin, DebateMixin, PickerMixin, MenuMixin, LlmMixin, MemoryMixin):
    def __init__(self, config, bots, provider, api_key, state_path=STATE_PATH):
        s = config["settings"]
        self.allowed = set(s["allowed_chat_ids"])
        self.chance = s["jump_in_chance"]
        self.max_chain = s["max_chain"]
        self.group_aliases = tuple(s.get("group_aliases", []))
        self.openers_on = s.get("openers", True)
        self.quiet_hours = s.get("quiet_hours", 3)
        self.active_hours = parse_active_hours(s.get("active_hours", "08:00-23:00"))
        self.openers_per_day = s.get("openers_per_day", 3)
        self.debate_on = s.get("debate", True)
        self.debating = set()  # chat ids with a debate running
        self.last_topic = {}  # chat id -> topic of the last debate
        self.pickers = PickerBook()
        self.debate_topics = load_topics()
        self.news_feeds = s.get("news_feeds", [])  # [{name, url}]; only the config picks URLs
        self.news_cache = None  # (fetched at, items)
        self.ask_allowed = set(s.get("ask_allowed_user_ids", []))
        self.boss_names = {}  # ask-allowed user id -> Telegram first name (never the @username)
        self.ask_per_day = s.get("ask_per_day", 5)
        self.ask_timeout = s.get("ask_timeout_s", 90)
        self.ask_model = s.get("ask_model", "claude-sonnet-5-5")
        self.ask_run_as = s.get("ask_run_as", "")
        self.ask_claude_path = s.get("ask_claude_path", "")  # empty = find claude on PATH
        self.asking = False  # one /ask at a time
        self.ask_boxes = AskBoxes()
        self.run_claude = run_claude  # replaced in tests
        self.http = httpx.Client(timeout=10, follow_redirects=True, headers={"User-Agent": "kopitiam-relay"})
        self.memory_on = s.get("memory", True)
        self.memory_every = s.get("memory_every", 50)
        self.memory_max_lines = s.get("memory_max_lines", 30)
        self.events_on = s.get("daily_events", True)
        self.reactions_on = s.get("reactions", True)
        self.reaction_chance = s.get("reaction_chance", 0.15)
        self.max_tokens = s["max_tokens"]
        self.timezone = s.get("timezone", "Asia/Singapore")
        self.clock = datetime.now
        self.bots = bots
        self.kaypoh = bot_by_id(bots, "kaypoh")  # fixed roles: news and ask
        self.auntie = bot_by_id(bots, "auntie")  # the stall: debate host, and "closed" for "yall"
        self.ahlian = bot_by_id(bots, "ahlian")  # pure chat; argues in debates
        self.closed_notes = ClosedNotices(30)
        self.limit_notes = ClosedNotices(1)  # the rate-limit window is one minute
        if provider == "deepseek":
            self.llm = httpx.Client(
                base_url="https://api.deepseek.com",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=60,
            )
            self.call_provider = self.complete_deepseek
        else:
            import anthropic  # only needed for the claude provider

            self.llm = anthropic.Anthropic(api_key=api_key, timeout=60, max_retries=0)  # with_retries does the retrying
            self.call_provider = self.complete_claude
        self.history = History(s["history_size"], buffer_max=s.get("memory_buffer_max", 200))
        self.members = {}  # chat id -> {user id: first name} of humans who have spoken
        self.notes = {}  # chat id -> {bot id: [note lines about the humans]}
        self.counts = {}  # chat id -> human messages seen
        self.state_path = state_path
        load_state(self.state_path, self.history, self.members, self.notes, self.counts)
        self.budget = Budget(s["daily_call_cap"], s["user_msgs_per_min"])
        self.rng = random.Random()
        self.lock = threading.Lock()  # one human message handled at a time
        self.seen = {}  # message key -> what the first copy decided
        self.seen_order = deque(maxlen=1000)
        self.last_jump_in = {}  # chat id -> id of the character who last jumped in (does not jump in twice in a row)
        self.next_opener = {}  # chat id -> index of the character who opens next (they take turns)
        self.warned = set()
        self.opener_counts = DailyCounter(self.now)
        self.ask_counts = DailyCounter(self.now)
        self.last_activity = {chat_id: self.now() for chat_id in self.allowed}  # last message in each group
        self.api = {}

    def now(self):
        return self.clock(ZoneInfo(self.timezone))

    def message_time(self, msg):
        """Telegram send time of `msg` in the group's time zone (now, if the message has no date)."""
        if not msg.get("date"):
            return self.now()
        return datetime.fromtimestamp(msg["date"], ZoneInfo(self.timezone))

    # -- polling -----------------------------------------------------------

    def poll(self, bot):
        api = self.api[bot.id]
        offset = None
        while True:
            try:
                params = {"timeout": 30, "allowed_updates": ["message", "callback_query"]}
                if offset is not None:
                    params["offset"] = offset
                for update in api.call("getUpdates", **params):
                    offset = update["update_id"] + 1
                    self.handle_update(update, bot)
            except Exception as e:  # keep polling whatever happens; never print URLs
                log.warning("%s poll error: %s %s", bot.name, type(e).__name__, e if isinstance(e, TelegramError) else "")
                time.sleep(5)

    def handle_update(self, update, poller=None):
        """Handle one update. `poller` is the bot whose getUpdates call returned it."""
        if "callback_query" in update:
            self.handle_callback(update["callback_query"], poller)
            return
        msg = update.get("message")
        if not msg or not msg.get("text"):
            return
        chat = msg["chat"]
        chat_id = chat["id"]
        if chat_id not in self.allowed:
            if chat["type"] in ("group", "supergroup") and chat_id not in self.warned:
                self.warned.add(chat_id)
                log.info("Unlisted group chat id %s (%s): add it to allowed_chat_ids in config.toml", chat_id, chat.get("title"))
            return
        sender = msg.get("from") or {}
        if sender.get("is_bot"):
            return
        with self.lock:
            key = message_key(msg)
            quoted = msg.get("reply_to_message") or {}
            reply_to = quoted.get("from", {}).get("id")
            log.info("Update copy | chat %s | from %s | reply_to %s", chat_id, sender.get("id"), reply_to)
            if key in self.seen:  # every bot receives the same message, maybe with less reply info
                self.handle_late_copy(self.seen[key], quoted, reply_to, chat_id, msg, poller)
                return
            if self.hold_for_host(key, chat_id, sender.get("id"), msg, poller):
                return
            if len(self.seen_order) == self.seen_order.maxlen:
                self.seen.pop(self.seen_order[0], None)
            record = {"line": None, "reply_to": reply_to, "kind": "none", "direct": set(), "reactions": [],
                      "ids": self.pickers.held.pop(key, {}),
                      "command": is_command(msg["text"])}
            if poller:
                record["ids"][poller.id] = msg["message_id"]
            self.seen[key] = record
            self.seen_order.append(key)

            if sender.get("id") in self.ask_allowed and sender.get("first_name"):
                self.boss_names[sender["id"]] = sender["first_name"]
            name = sender.get("first_name") or sender.get("username") or "Someone"
            record["name"] = name
            self.last_activity[chat_id] = self.now()
            self.members.setdefault(chat_id, {})[str(sender.get("id"))] = name
            record["line"] = self.history.add(chat_id, reply_label(name, quoted, self.bots), msg["text"], self.message_time(msg))
            self.counts[chat_id] = self.counts.get(chat_id, 0) + 1
            self.save()
            log.info("Chat %s | %s: %r", chat_id, name, msg["text"])
            if not self.budget.allow_user(sender.get("id")):  # in history like any message, but no reply
                log.info("Rate limit hit for user %s", sender.get("id"))
                self.react_rate_limited(record, chat_id, sender.get("id"), msg["text"], reply_to)
                return
            ask = parse_ask(msg["text"], self.bots)
            if ask is not None:
                self.start_ask(chat_id, sender, ask)
                self.maybe_update_notes(chat_id)
                return
            news_topic = parse_news(msg["text"], [b.username for b in self.bots]) if self.news_feeds else None
            if news_topic is not None:
                self.send_news(chat_id, news_topic)
                self.maybe_update_notes(chat_id)
                return
            topic = parse_debate(msg["text"], [b.username for b in self.bots]) if self.debate_on else None
            if topic is not None:
                if topic:
                    self.start_debate(chat_id, topic)
                else:
                    self.send_picker(chat_id)
                self.maybe_update_notes(chat_id)
                return
            if record["command"]:
                return  # a command is only ever a command: never a chat reply
            if self.reply_as_typed(chat_id, sender, name, quoted, msg["text"]):
                self.maybe_update_notes(chat_id)
                return
            closed = self.budget.is_closed(chat_id)
            decision = decide_responders(
                msg["text"], reply_to, self.bots, 0.0 if closed else self.chance, self.rng, self.group_aliases,
                avoid=self.last_jump_in.get(chat_id),
            )
            direct, record["kind"] = decision.bots, decision.kind
            if decision.kind == "jump":
                self.last_jump_in[chat_id] = direct[0].id
            if closed:  # no jump-ins, openers or random reactions; only a sign of life for who was addressed
                if decision.kind == "group":
                    direct = [self.auntie]
                record["direct"] = {b.name for b in direct}
                self.show_closed(record, chat_id, direct)
                return
            record["direct"] = {b.name for b in direct}
            for bot in direct:
                log.info("Reply decision: %s replies (%s)", bot.name, reply_reason(msg["text"], reply_to, bot, self.group_aliases))
            run_chain(direct, self.bots, lambda b: self.reply(b, chat_id, direct=b in direct and decision.kind != "jump", record=record), self.max_chain)
            self.maybe_update_notes(chat_id)
            if not direct and self.reactions_on:
                reaction = pick_reaction(self.bots, self.reaction_chance, self.rng)
                if reaction:
                    record["reactions"].append(reaction)
                    self.try_react(record, chat_id)

    def limited_addressee(self, text, reply_to):
        """The character a dropped message was for: the owner of its command, or who it names or replies to. Else None."""
        usernames = [b.username for b in self.bots]
        if parse_ask(text, self.bots) is not None or (self.news_feeds and parse_news(text, usernames) is not None):
            return self.kaypoh
        if self.debate_on and parse_debate(text, usernames) is not None:
            return self.auntie
        bots = decide_responders(text, reply_to, self.bots, 0.0, self.rng, self.group_aliases).bots
        return bots[0] if bots else None

    def react_rate_limited(self, record, chat_id, user_id, text, reply_to):
        """A message over the per-user rate limit gets a sign from the character it was for, never silence."""
        record["limited"] = True
        record["limit_user"] = user_id
        bot = self.limited_addressee(text, reply_to)
        if bot is None:
            return  # a late copy may show a reply to a character
        record["direct"] = {bot.name}
        self.show_limited(record, chat_id, bot)

    def show_limited(self, record, chat_id, bot):
        """The sign for a dropped message. The closed sign wins when the daily cap is reached. Else the character
        says its rate-limit line once per user per window, and after that reacts with its fixed emoji."""
        if self.budget.is_closed(chat_id):
            self.show_closed(record, chat_id, [bot])
        elif self.limit_notes.due((chat_id, record["limit_user"]), bot.id, self.now()):
            self.say_fixed(bot, chat_id, bot.rate_limit_line)
        else:
            record["reactions"].append((bot, bot.reaction_emojis[0]))
            self.try_react(record, chat_id)

    def boss_name(self, chat_id):
        """First name of the /ask boss for fixed lines: seen in their messages, else asked once from Telegram
        (getChatMember through Kaypoh's bot) and cached, else "boss"."""
        for user_id in sorted(self.ask_allowed):
            if user_id not in self.boss_names:
                try:
                    member = self.api[self.kaypoh.id].call("getChatMember", chat_id=chat_id, user_id=user_id)
                    first_name = member["user"].get("first_name")
                    if first_name:
                        self.boss_names[user_id] = first_name
                except Exception as e:
                    log.warning("Cannot look up the boss name: %s", type(e).__name__)
            if user_id in self.boss_names:
                return self.boss_names[user_id]
        return "boss"

    def show_closed(self, record, chat_id, bots):
        """The daily cap is reached: each addressed character says its closed line at most once per 30 minutes,
        and reacts with 😴 in between. Neither costs an LLM call."""
        for bot in bots:
            if self.closed_notes.due(chat_id, bot.id, self.now()):
                self.say_fixed(bot, chat_id, bot.closed_line)
            else:
                record["reactions"].append((bot, SLEEP_EMOJI))
        self.try_react(record, chat_id)

    def try_react(self, record, chat_id):
        """Send the pending reactions, each through its bot's own copy of the message (each bot has its own message ids)."""
        waiting = []
        for bot, emoji in record["reactions"]:
            message_id = record["ids"].get(bot.id)
            if message_id is None:
                waiting.append((bot, emoji))  # that bot's poller has not seen the message yet; a late copy tries again
                continue
            log.info("Chat %s | %s reacts %s", chat_id, bot.name, emoji)
            try:
                self.api[bot.id].call(
                    "setMessageReaction", chat_id=chat_id, message_id=message_id, reaction=[{"type": "emoji", "emoji": emoji}]
                )
            except Exception as e:
                log.warning("%s reaction error: %s", bot.name, type(e).__name__)
        record["reactions"] = waiting

    def handle_late_copy(self, record, quoted, reply_to, chat_id, msg=None, poller=None):
        """A later poller's copy of a handled message may carry the reply info the first copy lacked."""
        if poller and msg:
            record["ids"][poller.id] = msg["message_id"]
            self.try_react(record, chat_id)
        if record.get("command"):
            return  # a command never goes to chat routing, whatever the copy shows
        if record.get("limited") and reply_to is not None and record["reply_to"] is None:
            record["reply_to"] = reply_to
            record["line"][0] = reply_label(record["name"], quoted, self.bots)
            self.save()
        if record.get("limited") and reply_to is not None and not record["direct"]:
            bot = next((b for b in self.bots if b.bot_id == reply_to), None)
            if bot:  # the first copy showed no addressee; this one is a reply to a character
                record["direct"].add(bot.name)
                self.show_limited(record, chat_id, bot)
            return
        if record["line"] is None or reply_to is None or record["reply_to"] is not None:
            return
        record["reply_to"] = reply_to
        record["line"][0] = reply_label(record["name"], quoted, self.bots)
        self.save()
        if msg and self.reply_as_typed(chat_id, msg["from"], record["name"], quoted, msg["text"]):
            return
        bot = next((b for b in self.bots if b.bot_id == reply_to), None)
        if bot is None or bot.name in record["direct"] or record["kind"] not in ("none", "jump"):
            return  # a message that named someone, or said "yall", was already decided
        record["direct"].add(bot.name)
        log.info("Reply decision: %s replies (late copy shows reply to it)", bot.name)
        if self.budget.is_closed(chat_id):
            self.show_closed(record, chat_id, [bot])
            return
        run_chain([bot], self.bots, lambda b: self.reply(b, chat_id, direct=True, record=record), self.max_chain)

    # -- one reply ---------------------------------------------------------

    def reply(self, bot, chat_id, instruction=None, direct=False, record=None):
        """One LLM reply. Returns its text, or None (cap reached, or the call failed).
        A failed call on a direct message or command says the character's failed line, except on a network error:
        then nothing is posted (the network is down, and a late "say again?" only confuses). /ask is the exception
        on purpose: the owner typed a command, so its caller still posts ASK_FAILED_LINE when this returns None.
        If the cap runs out here, a directly addressed character gives its closed sign (`record`: the message, for the 😴 reaction)."""
        if self.budget.take_call(chat_id) == "closed":
            if direct:
                self.show_closed(record or {"ids": {}, "reactions": []}, chat_id, [bot])
            return None
        text = None
        try:
            text = self.generate(bot, chat_id, instruction)
        except NetworkError as e:
            log.warning("%s LLM network error after retries: %s; nothing posted", bot.name, e)
            return None
        except Exception as e:
            log.warning("%s LLM error: %s", bot.name, type(e).__name__)
        if not text:
            if direct:
                self.say_fixed(bot, chat_id, bot.failed_line)
            return None
        self.send(bot, chat_id, text)
        self.history.add(chat_id, bot.name, text, self.now())
        self.last_activity[chat_id] = self.now()
        self.save()
        return text

    # -- characters start chats ---------------------------------------------

    def timer(self):
        """Every minute, close old topic pickers and check whether a quiet group needs an opener."""
        while True:
            time.sleep(60)
            self.close_expired_pickers()
            if not self.openers_on:
                continue
            for chat_id in self.allowed:
                try:
                    self.maybe_open(chat_id)
                except Exception as e:
                    log.warning("Opener error: %s", type(e).__name__)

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

    def send_poll(self, bot, chat_id, question, options):
        log.info("Chat %s | %s poll: %r %r", chat_id, bot.name, question, options)
        try:
            self.api[bot.id].call(
                "sendPoll", chat_id=chat_id, question=question, options=[{"text": o} for o in options], is_anonymous=False
            )
        except Exception as e:
            log.warning("%s poll error: %s", bot.name, type(e).__name__)

    def save(self):
        try:
            save_state(self.state_path, self.history, self.members, self.notes, self.counts)
        except OSError as e:
            log.warning("Cannot save state: %s", type(e).__name__)

    def say_fixed(self, bot, chat_id, text):
        """Post a ready-made line (no LLM call) and keep it in the history."""
        self.send(bot, chat_id, text)
        self.history.add(chat_id, bot.name, text, self.now())
        self.save()

    def send(self, bot, chat_id, text):
        log.info("Chat %s | %s: %r", chat_id, bot.name, text)
        try:
            self.api[bot.id].call("sendMessage", chat_id=chat_id, text=text)
        except Exception as e:
            log.warning("%s send error: %s", bot.name, type(e).__name__)

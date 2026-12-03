"""Signs that cost no LLM call: emoji reactions, and the closed and rate-limit lines."""

import logging

from .ask import parse_ask
from .debate import parse_debate
from .news import parse_news
from .routing import decide_responders

log = logging.getLogger("kopitiam")

SLEEP_EMOJI = "😴"  # reaction in place of a closed line when one was said recently


class SignsMixin:
    """Relay methods for reactions and fixed signs."""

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

    def show_closed(self, record, chat_id, bots):
        """The daily cap is reached: one friend message gets at most one closed line, from the first addressed
        character who has not said theirs in the last 30 minutes. Every other addressed one reacts with 😴.
        Neither costs an LLM call. `record` (the message) remembers that the line was said."""
        for bot in bots:
            if not record.get("closed_said") and self.closed_notes.due(chat_id, bot.id, self.now()):
                record["closed_said"] = True
                self.say_fixed(bot, chat_id, bot.closed_line)
            else:
                record["reactions"].append((bot, SLEEP_EMOJI))
        self.try_react(record, chat_id)

    def react_to_tiny(self, record, chat_id, bot):
        """One emoji reaction in place of an LLM reply to a tiny reply. The `reactions` switch does not apply:
        this replaces a reply."""
        record["direct"].add(bot.name)
        log.info("Reply decision: %s reacts (tiny reply)", bot.name)
        record["reactions"].append((bot, self.rng.choice(bot.reaction_emojis)))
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

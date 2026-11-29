"""The Telegram "/" menu."""

import logging

from .telegram import TelegramError

log = logging.getLogger("kopitiam")


# One list for the whole group, shown only on Kaypoh's bot (Auntie and Ah Lian register an empty list),
# so the group sees one block, not six. Commands still work when typed with any bot's @handle.
# In menu order. A new command must be added here too (a test checks that each "/name" parser has an entry).
MENU_COMMANDS = [
    {"command": "news", "description": "Latest headlines, Kaypoh's version"},
    {"command": "debate", "description": "Kaypoh vs Ah Lian, Auntie judges"},
    {"command": "ask", "description": "Kaypoh looks it up online (boss only)"},
]


def menu_commands(enabled):
    """The [{command, description}] list for the menu: the commands whose names are in `enabled`."""
    return [dict(c) for c in MENU_COMMANDS if c["command"] in enabled]


class MenuMixin:
    """Relay method that registers the menu."""

    def register_commands(self):
        """setMyCommands for each bot: the list on Kaypoh's bot, an empty list on the others.
        Also deletes the old per-owner menus (scope chat_member) that earlier versions set.
        A failed call only logs a warning."""
        enabled = {"ask"}
        if self.news_feeds:
            enabled.add("news")
        if self.debate_on:
            enabled.add("debate")
        for bot in self.bots:
            commands = menu_commands(enabled) if bot is self.kaypoh else []
            self.call_menu(bot, "setMyCommands", {"type": "default"}, commands=commands)
            for chat_id in sorted(self.allowed):
                for user_id in sorted(self.ask_allowed):
                    self.call_menu(bot, "deleteMyCommands", {"type": "chat_member", "chat_id": chat_id, "user_id": user_id})

    def call_menu(self, bot, method, scope, **params):
        try:
            self.api[bot.id].call(method, scope=scope, **params)
        except Exception as e:
            detail = e if isinstance(e, TelegramError) else ""  # httpx text can hold the token
            log.warning("%s failed for %s (%s): %s %s", method, bot.name, scope["type"], type(e).__name__, detail)

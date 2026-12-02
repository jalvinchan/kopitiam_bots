"""The Telegram "/" menu."""

import logging

from .llm import NetworkError
from .startup import retry_menu
from .telegram import TelegramError

log = logging.getLogger("kopitiam")


# One list for the whole group, shown only on Kaypoh's bot (Auntie and Ah Lian register an empty list),
# so the group sees one block, not six. Commands still work when typed with any bot's @handle.
# OWNER_COMMANDS show only in the menu of an /ask-allowed user (scope chat_member), not in the group's.
# In menu order. A new command must be added here too (a test checks that each "/name" parser has an entry).
MENU_COMMANDS = [
    {"command": "news", "description": "Latest headlines, Kaypoh's version"},
    {"command": "debate", "description": "Kaypoh vs Ah Lian, Auntie judges"},
    {"command": "ask", "description": "Kaypoh looks it up online (boss only)"},
]


OWNER_COMMANDS = {"ask"}


def menu_commands(enabled):
    """The [{command, description}] list for the menu: the commands whose names are in `enabled`."""
    return [dict(c) for c in MENU_COMMANDS if c["command"] in enabled]


class MenuMixin:
    """Relay method that registers the menu."""

    def register_commands(self):
        """setMyCommands for each bot. Kaypoh's bot: everyone's list, and for each /ask-allowed user in each
        allowed group their own list with /ask too (Telegram shows a member that list instead of everyone's).
        The other bots: an empty list, and no per-user list. A failed call only logs a warning."""
        enabled = set(OWNER_COMMANDS)
        if self.news_feeds:
            enabled.add("news")
        if self.debate_on:
            enabled.add("debate")
        for bot in self.bots:
            everyone = menu_commands(enabled - OWNER_COMMANDS) if bot is self.kaypoh else []
            self.call_menu(bot, "setMyCommands", {"type": "default"}, commands=everyone)
            for chat_id in sorted(self.allowed):
                for user_id in sorted(self.ask_allowed):
                    scope = {"type": "chat_member", "chat_id": chat_id, "user_id": user_id}
                    if bot is self.kaypoh:
                        self.call_menu(bot, "setMyCommands", scope, commands=menu_commands(enabled))
                    else:
                        self.call_menu(bot, "deleteMyCommands", scope)

    def call_menu(self, bot, method, scope, **params):
        try:
            retry_menu(lambda: self.api[bot.id].call(method, scope=scope, **params))
        except Exception as e:
            detail = e if isinstance(e, (TelegramError, NetworkError)) else ""  # httpx text can hold the token
            log.warning("%s failed for %s (%s): %s %s", method, bot.name, scope["type"], type(e).__name__, detail)

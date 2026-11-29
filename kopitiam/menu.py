"""The Telegram "/" menu."""

import logging

from .telegram import TelegramError

log = logging.getLogger("kopitiam")


# -- Telegram "/" menu -----------------------------------------------------
# Every command the relay handles, in menu order. A new command must be added here too
# (a test checks that each "/name" parser in this file has an entry).
# host_only: only the host character's bot lists it (that bot posts the answer), so the
# group menu does not show it three times. owner_only: shown only to ask_allowed_user_ids.
MENU_COMMANDS = [
    {"command": "news", "description": "Gossip about the latest headlines (/news [word])", "host_only": True, "owner_only": False},
    {"command": "debate", "description": "Start a 3-round debate (/debate <topic>)", "host_only": True, "owner_only": False},
    {"command": "ask", "description": "Search the web, this character retells it (/ask <question>)", "host_only": False, "owner_only": True},
]


def menu_commands(is_host, enabled, owner):
    """The [{command, description}] list one bot shows in the "/" menu.

    `enabled` is the set of command names that are switched on; `owner` adds the owner-only ones."""
    return [
        {"command": c["command"], "description": c["description"]}
        for c in MENU_COMMANDS
        if c["command"] in enabled and (is_host or not c["host_only"]) and (owner or not c["owner_only"])
    ]


class MenuMixin:
    """Relay method that registers the menu."""

    def register_commands(self):
        """setMyCommands for each bot: one list for everyone, plus a fuller list for each
        owner in each allowed group (scope chat_member). A failed call only logs a warning."""
        enabled = {"ask"}
        if self.news_feeds:
            enabled.add("news")
        if self.debate_on:
            enabled.add("debate")
        host = self.bot_named(self.host_name)
        for bot in self.bots:
            is_host = bot is host
            scopes = [({"type": "default"}, menu_commands(is_host, enabled, owner=False))]
            owner_list = menu_commands(is_host, enabled, owner=True)
            for chat_id in sorted(self.allowed):
                for user_id in sorted(self.ask_allowed):
                    scopes.append(({"type": "chat_member", "chat_id": chat_id, "user_id": user_id}, owner_list))
            for scope, commands in scopes:
                try:
                    self.api[bot.id].call("setMyCommands", commands=commands, scope=scope)
                except Exception as e:
                    detail = e if isinstance(e, TelegramError) else ""  # httpx text can hold the token
                    log.warning("setMyCommands failed for %s (%s): %s %s", bot.name, scope["type"], type(e).__name__, detail)

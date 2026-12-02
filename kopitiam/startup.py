"""Start-up: log in each bot and register the menus, trying again when the network is not there yet."""

import logging

from .llm import with_retries
from .telegram import Telegram

log = logging.getLogger("kopitiam")

LOGIN_WAITS_S = (2, 4, 8, 16, 30)  # about one minute in total, then give up
LOGIN_WINDOW_S = 90  # also when each try is slow (a connect timeout)
MENU_WAITS_S = (2, 4)  # short: there are many menu calls, and a failed one only leaves an old menu
MENU_WINDOW_S = 20


def retry_login(call):
    """call(), tried again on network errors. Raises llm.NetworkError when every try failed."""
    return with_retries(call, waits=LOGIN_WAITS_S, window=LOGIN_WINDOW_S, what="Telegram")


def retry_menu(call):
    return with_retries(call, waits=MENU_WAITS_S, window=MENU_WINDOW_S, what="Telegram")


def connect(relay, bots, make_client=Telegram):
    """Give the relay one Telegram client per bot, learn each bot's name and id, and register the menus."""
    for bot in bots:
        api = relay.api[bot.id] = make_client(bot.token)
        me = retry_login(lambda: api.call("getMe"))
        bot.username, bot.bot_id = me["username"], me["id"]
        log.info("%s is @%s", bot.name, bot.username)
    relay.register_commands()

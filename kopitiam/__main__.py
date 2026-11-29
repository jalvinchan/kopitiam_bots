"""Entry point: `python -m kopitiam`."""

import logging
import logging.handlers
import os
import sys
import threading
import time

from .characters import load_bots
from .config import DATA_DIR, HERE, LOG_DIR, LOG_PATH, load_config, load_env
from .llm import pick_provider
from .relay import Relay
from .telegram import Telegram

log = logging.getLogger("kopitiam")


def main():
    LOG_DIR.mkdir(exist_ok=True)
    DATA_DIR.mkdir(exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )  # holds friends' messages: keep it private
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=[logging.StreamHandler(), file_handler])
    logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs URLs, which contain tokens

    load_env(HERE / ".env")
    config = load_config(HERE / "config.toml", HERE / "config.local.toml")
    provider, key_var, default_model = pick_provider(config["settings"])
    api_key = os.environ.get(key_var)
    if not api_key:
        sys.exit(f"Missing {key_var} in .env (provider = {provider!r})")

    bots = load_bots(config, default_model)
    relay = Relay(config, bots, provider, api_key)
    for bot in bots:
        relay.api[bot.id] = Telegram(bot.token)
        me = relay.api[bot.id].call("getMe")
        bot.username, bot.bot_id = me["username"], me["id"]
        log.info("%s is @%s", bot.name, bot.username)
    relay.register_commands()
    if not relay.allowed:
        log.info("allowed_chat_ids is empty: add the bots to a group, send a message, read the chat id here.")

    for bot in bots:
        threading.Thread(target=relay.poll, args=(bot,), daemon=True).start()
    threading.Thread(target=relay.timer, daemon=True).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        log.info("Bye")


if __name__ == "__main__":
    main()

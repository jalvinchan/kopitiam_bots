"""The simulated group: numbered messages, a fake Telegram that prints, and the relay built for it."""

import os
import threading
from types import SimpleNamespace

from ..characters import load_bots
from ..config import HERE, load_config, load_env
from ..llm import pick_provider
from ..relay import Relay
from .parse import ASK_USER, FAKE_USERS, SIM_CHAT_ID


class Board:
    """Every message shown so far, by number. Humans and characters share one numbering."""

    def __init__(self, out):
        self.out = out
        self.lock = threading.Lock()
        self.messages = {}  # number -> {"id", "name", "text"} of the author
        self.last = 0

    def add(self, author_id, name, text):
        with self.lock:
            self.last += 1
            self.messages[self.last] = {"id": author_id, "name": name, "text": text}
            return self.last

    def show(self, line):
        with self.lock:
            self.out.write(line + "\n")
            self.out.flush()

    def quoted(self, number):
        """The reply_to_message dict for a shown message, or None for an unknown number."""
        m = self.messages.get(number)
        if m is None:
            return None
        return {"from": {"id": m["id"], "first_name": m["name"]}, "text": m["text"]}


class FakeTelegram:
    """Stands in for one bot's Telegram client: prints what Telegram would show."""

    def __init__(self, bot, board):
        self.bot, self.board = bot, board
        self.menus = []  # (scope type, commands) from the last setMyCommands calls

    def call(self, method, **params):
        if method == "sendMessage":
            n = self.board.add(self.bot.bot_id, self.bot.name, params["text"])
            self.board.show(f"[{n}] {self.bot.name}: {params['text']}")
        elif method == "sendPoll":
            options = [o["text"] for o in params["options"]]
            n = self.board.add(self.bot.bot_id, self.bot.name, f"(poll) {params['question']}")
            self.board.show(f"[{n}] {self.bot.name} posts a POLL: {params['question']}")
            self.board.show("      " + "  ".join(f"({i}) {o}" for i, o in enumerate(options, 1)))
        elif method == "setMessageReaction":
            emoji = params["reaction"][0]["emoji"]
            self.board.show(f"      ({self.bot.name} reacts {emoji} to [{params['message_id']}])")
        elif method == "setMyCommands":
            self.menus.append((params["scope"]["type"], params["commands"]))
        return True


def build_relay(root, paths, board, env_path=None):
    """A Relay wired to fake Telegram, with the sim's own state file. Returns the relay.

    Real chat ids and the /ask allow list from config.local.toml are replaced by fake ones;
    only provider settings carry over."""
    load_env(env_path or HERE / ".env")
    config = load_config(HERE / "config.toml", HERE / "config.local.toml")
    config["settings"]["allowed_chat_ids"] = [SIM_CHAT_ID]
    config["settings"]["ask_allowed_user_ids"] = [FAKE_USERS[ASK_USER]]
    provider, key_var, default_model = pick_provider(config["settings"])
    api_key = os.environ.get(key_var)
    if not api_key:
        raise SystemExit(f"Missing {key_var} (put it in .env or the environment; provider = {provider!r})")
    for c in config["characters"]:
        os.environ[f"TELEGRAM_TOKEN_{c['id'].upper()}"] = "sim-not-a-token"  # load_bots needs one; no Telegram client is made
    bots = load_bots(config, default_model)
    for i, bot in enumerate(bots, start=1):
        bot.username, bot.bot_id = f"{bot.id}_sim_bot", 100 + i
    relay = Relay(config, bots, provider, api_key, paths.state)
    relay.api = {bot.id: FakeTelegram(bot, board) for bot in bots}
    return relay

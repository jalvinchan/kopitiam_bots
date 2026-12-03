"""The simulated group: numbered messages, a fake Telegram that prints, and the relay built for it."""

import os
import threading
import tomllib
from types import SimpleNamespace

from ..characters import load_bots
from ..config import load_config, load_env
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
        self.picker = None  # (message number, sending bot's id, button data) of the last message with buttons
        self.taps = 0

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
        return {"message_id": number, "date": number, "from": {"id": m["id"], "first_name": m["name"]}, "text": m["text"]}


class FakeTelegram:
    """Stands in for one bot's Telegram client: prints what Telegram would show."""

    def __init__(self, bot, board):
        self.bot, self.board = bot, board
        self.menus = []  # (scope type, commands) from the last setMyCommands calls

    def call(self, method, **params):
        if method == "sendMessage":
            n = self.board.add(self.bot.bot_id, self.bot.name, params["text"])
            self.board.show(f"[{n}] {self.bot.name}: {params['text']}")
            self.show_markup(n, params.get("reply_markup") or {})
            return {"message_id": n, "date": n}
        elif method == "editMessageText":
            n = params["message_id"]
            self.board.messages[n]["text"] = params["text"]
            self.board.show(f"[{n}] {self.bot.name} (edited, no buttons): {params['text']}")
        elif method == "answerCallbackQuery":
            if params.get("text"):
                self.board.show(f"      (pop-up: {params['text']})")
        elif method == "sendPoll":
            options = [o["text"] for o in params["options"]]
            n = self.board.add(self.bot.bot_id, self.bot.name, f"(poll) {params['question']}")
            self.board.show(f"[{n}] {self.bot.name} posts a POLL: {params['question']}")
            self.board.show("      " + "  ".join(f"({i}) {o}" for i, o in enumerate(options, 1)))
            return {"message_id": n, "date": n, "poll": {"id": str(n)}}
        elif method == "setMessageReaction":
            emoji = params["reaction"][0]["emoji"]
            self.board.show(f"      ({self.bot.name} reacts {emoji} to [{params['message_id']}])")
        elif method == "getChatMember":
            name = next((n for n, i in FAKE_USERS.items() if i == params["user_id"]), None)
            if name is None:
                raise RuntimeError("unknown fake user")
            return {"status": "member", "user": {"id": params["user_id"], "first_name": name}}
        elif method == "setMyCommands":
            self.menus.append((params["scope"]["type"], params["commands"]))
        return True

    def show_markup(self, number, markup):
        if markup.get("force_reply"):
            self.board.show(f"      (reply box opens: type reply {number}: <your text>)")
        buttons = [button for row in markup.get("inline_keyboard", []) for button in row]
        if buttons:
            self.board.picker = (number, self.bot.id, [b["callback_data"] for b in buttons])
            for i, button in enumerate(buttons, 1):
                self.board.show(f"      (tap {i}) {button['text']}")


# The only settings taken from config.local.toml: LLM choice. Everything else (chat ids, user ids,
# ask_run_as, ask_claude_path...) stays at its config.toml default.
LOCAL_SETTINGS_KEPT = ("provider", "default_model", "claude_model", "max_tokens")


def build_relay(root, paths, board, env_path=None):
    """A Relay wired to fake Telegram, with the sim's own state file. Returns the relay.

    Settings come from root/config.toml. From root/config.local.toml only LOCAL_SETTINGS_KEPT
    carry over; the chat and /ask user lists are the sim's fake ones."""
    load_env(env_path or root / ".env")
    config = load_config(root / "config.toml", root / "no-local-config")
    local_path = root / "config.local.toml"
    if local_path.exists():
        with open(local_path, "rb") as f:
            local = tomllib.load(f).get("settings", {})
        config["settings"].update({k: local[k] for k in LOCAL_SETTINGS_KEPT if k in local})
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

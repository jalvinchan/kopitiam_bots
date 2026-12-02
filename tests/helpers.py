"""Shared fakes and builders for the tests."""

import itertools
import tempfile
from pathlib import Path
from types import SimpleNamespace
from kopitiam.relay import Relay


K = SimpleNamespace(ask_wait_lines=("kaypoh wait",), closed_line="kaypoh closed", rate_limit_line="kaypoh slow down", failed_line="kaypoh failed", id="kaypoh", name="Kaypoh", username="kaypoh_bot", busy_line="wait lah", refuse_line="too tired", bot_id=1, model="m", persona="p", aliases=("Kaypoh",), reaction_emojis=("👀",), text_emojis=("👀",))
A = SimpleNamespace(ask_wait_lines=(), closed_line="auntie closed", rate_limit_line="auntie slow down", failed_line="auntie failed", id="auntie", name="Auntie", username="auntie_bot", busy_line="wait lah", refuse_line="too tired", bot_id=2, model="m", persona="p", aliases=("Auntie", "Aunty"), reaction_emojis=("👍",), text_emojis=())
L = SimpleNamespace(ask_wait_lines=(), closed_line="ahlian closed", rate_limit_line="ahlian slow down", failed_line="ahlian failed", id="ahlian", name="Ah Lian", username="ahlian_bot", busy_line="wait lah", refuse_line="too tired", bot_id=3, model="m", persona="p", aliases=("Ah Lian", "Ahlian"), reaction_emojis=("💅",), text_emojis=("💅",))
BOTS = [K, A, L]


class FixedRng:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value

    def choice(self, items):
        return items[0]

    def sample(self, items, k):
        return list(items)[:k]


def names(bots):
    return [b.name for b in bots]


def make_relay(monkeypatch, replies, **extra):
    """Relay with fake replies. `replies[bot.name]` is the text that bot sends."""
    from kopitiam.relay import Relay

    settings = dict(
        allowed_chat_ids=[-1], jump_in_chance=0.0, max_chain=2, max_tokens=10,
        history_size=30, daily_call_cap=100, user_msgs_per_min=100, reactions=False,
    )
    settings.update(extra)
    state_path = Path(tempfile.mkdtemp()) / "state.json"  # never touch the real state.json
    relay = Relay({"settings": settings}, BOTS, "deepseek", "key", state_path)
    sent = []

    def fake_reply(bot, chat_id, instruction=None, direct=False, record=None):
        sent.append(bot.name)
        return replies[bot.name]

    monkeypatch.setattr(relay, "reply", fake_reply)
    return relay, sent


def human_update(i):
    return {"message": {"message_id": i, "date": i, "text": f"msg {i}", "chat": {"id": -1, "type": "group"},
                        "from": {"id": 7, "is_bot": False, "first_name": "Ali"}}}


USERNAMES = ["kaypoh_bot", "auntie_bot", "ahlian_bot"]


def debate_relay(monkeypatch, **extra):
    relay, _ = make_relay(monkeypatch, {}, **extra)
    relay.reply = type(relay).reply.__get__(relay)
    calls = []
    numbers = itertools.count(1)  # not len(calls): a test may clear the list

    def call(name, method, params):
        calls.append((name, method, params))
        n = next(numbers)
        return {"message_id": 1000 + n, "date": 5000 + n}  # what Telegram says about a sent message

    relay.api = {b.id: SimpleNamespace(call=lambda method, _b=b, **p: call(_b.name, method, p)) for b in BOTS}
    return relay, calls


def debate_update(i, text):
    u = human_update(i)
    u["message"]["text"] = text
    return u

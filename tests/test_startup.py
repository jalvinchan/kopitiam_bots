"""Tests for kopitiam: start-up. No network, no real waiting."""

from types import SimpleNamespace

import httpx
import pytest

from helpers import debate_relay
from kopitiam.llm import NetworkError
from kopitiam.startup import LOGIN_WAITS_S, connect
from kopitiam.telegram import TelegramError


def fake_bots():
    return [SimpleNamespace(id=i, name=n, token="t", username="", bot_id=0) for i, n in (("kaypoh", "Kaypoh"), ("auntie", "Auntie"))]


@pytest.fixture
def start(monkeypatch):
    """A relay with a recording register_commands, and the waits that start-up asks for."""
    relay, _ = debate_relay(monkeypatch)
    registered, waits = [], []
    relay.register_commands = lambda: registered.append(True)
    monkeypatch.setattr("kopitiam.llm.time.sleep", waits.append)
    return SimpleNamespace(relay=relay, registered=registered, waits=waits)


def client(failures):
    """make_client: getMe raises each of `failures` first, then answers."""
    def call(method, **params):
        if failures:
            raise failures.pop(0)
        return {"username": "some_bot", "id": 5}

    return lambda token: SimpleNamespace(call=call)


def test_a_connect_error_at_start_up_is_tried_again(start):
    bots = fake_bots()
    connect(start.relay, bots, client([httpx.ConnectError("x")] * 2))
    assert [(b.username, b.bot_id) for b in bots] == [("some_bot", 5)] * 2
    assert start.waits == [2, 4] and start.registered == [True]


def test_start_up_gives_up_after_about_a_minute(start):
    assert sum(LOGIN_WAITS_S) == 60
    with pytest.raises(NetworkError):
        connect(start.relay, fake_bots(), client([httpx.ConnectError("x")] * 99))
    assert start.waits == list(LOGIN_WAITS_S) and start.registered == []


def test_a_refusal_from_telegram_is_not_tried_again(start):
    with pytest.raises(TelegramError):
        connect(start.relay, fake_bots(), client([TelegramError("getMe: Unauthorized")]))
    assert start.waits == []


def test_a_menu_call_is_tried_again_and_then_only_warns(start, monkeypatch, caplog):
    del start.relay.register_commands  # the real one
    tries = []

    def call(method, **params):
        tries.append(method)
        raise httpx.ConnectError("https://secret-url")

    start.relay.api = {b.id: SimpleNamespace(call=call) for b in start.relay.bots}
    start.relay.register_commands()
    assert tries == ["setMyCommands"] * 9  # 3 bots, 3 tries each, and no crash
    assert "setMyCommands failed for Kaypoh" in caplog.text and "secret" not in caplog.text

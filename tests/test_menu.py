"""Tests for kopitiam: the "/" menu. No network."""

import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from helpers import K, A, L, BOTS, USERNAMES, debate_relay, debate_update




def test_menu_commands_per_bot():
    from kopitiam.menu import menu_commands
    on = {"ask", "news", "debate"}
    names_of = lambda cmds: [c["command"] for c in cmds]
    assert names_of(menu_commands(True, on, owner=False)) == ["news", "debate"]
    assert names_of(menu_commands(True, on, owner=True)) == ["news", "debate", "ask"]
    assert names_of(menu_commands(False, on, owner=False)) == []
    assert names_of(menu_commands(False, on, owner=True)) == ["ask"]
    assert names_of(menu_commands(True, {"ask"}, owner=True)) == ["ask"]  # news and debate switched off
    assert all(set(c) == {"command", "description"} and c["description"] for c in menu_commands(True, on, True))


def test_every_parsed_command_is_in_the_menu():
    import re, kopitiam.menu as menu, kopitiam.ask as ask, kopitiam.news as news, kopitiam.debate as debate
    from pathlib import Path
    parsed = set()
    for module in (ask, news, debate):
        parsed |= set(re.findall(r're\.match\(r"/(\w+)\(', Path(module.__file__).read_text()))
    assert parsed == {c["command"] for c in menu.MENU_COMMANDS}


def test_register_commands_scopes_owner_list_and_survives_failure(monkeypatch):
    from kopitiam.telegram import TelegramError
    relay, _ = debate_relay(monkeypatch, ask_allowed_user_ids=[42], allowed_chat_ids=[-1, -2],
                            news_feeds=[{"name": "N", "url": "u"}])
    calls = []

    def fake_call(bot, method, **p):
        calls.append((bot.name, p["scope"], [c["command"] for c in p["commands"]]))
        if bot is A:
            raise TelegramError("setMyCommands: Bad Request")

    relay.api = {b.id: SimpleNamespace(call=lambda method, _b=b, **p: fake_call(_b, method, **p)) for b in BOTS}
    relay.register_commands()  # Auntie's failures must not raise
    assert ("Kaypoh", {"type": "default"}, ["news", "debate"]) in calls
    assert ("Kaypoh", {"type": "chat_member", "chat_id": -2, "user_id": 42}, ["news", "debate", "ask"]) in calls
    assert ("Ah Lian", {"type": "default"}, []) in calls
    assert ("Ah Lian", {"type": "chat_member", "chat_id": -1, "user_id": 42}, ["ask"]) in calls
    assert len(calls) == 9  # 3 bots x (default + 2 chats x 1 owner)



"""Tests for kopitiam: the "/" menu. No network."""

import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from helpers import K, A, L, BOTS, USERNAMES, debate_relay, debate_update




def test_menu_content_one_short_list_with_boss_only_ask():
    from kopitiam.menu import menu_commands
    assert menu_commands({"ask", "news", "debate"}) == [
        {"command": "news", "description": "Latest headlines, Kaypoh's version"},
        {"command": "debate", "description": "Kaypoh vs Ah Lian, Auntie judges"},
        {"command": "ask", "description": "Kaypoh looks it up online (boss only)"},
    ]
    assert [c["command"] for c in menu_commands({"ask"})] == ["ask"]  # news and debate switched off


def test_every_parsed_command_is_in_the_menu():
    import re, kopitiam.menu as menu, kopitiam.ask as ask, kopitiam.news as news, kopitiam.debate as debate
    from pathlib import Path
    parsed = set()
    for module in (ask, news, debate):
        parsed |= set(re.findall(r're\.match\(r"/(\w+)\(', Path(module.__file__).read_text()))
    assert parsed == {c["command"] for c in menu.MENU_COMMANDS}


def test_register_commands_only_kaypohs_bot_lists_them_and_old_owner_menus_are_deleted(monkeypatch):
    from kopitiam.telegram import TelegramError
    relay, _ = debate_relay(monkeypatch, ask_allowed_user_ids=[42], allowed_chat_ids=[-1, -2],
                            news_feeds=[{"name": "N", "url": "u"}])
    calls = []

    def fake_call(bot, method, **p):
        calls.append((bot.name, method, p["scope"], [c["command"] for c in p.get("commands", [])]))
        if bot is A:
            raise TelegramError("setMyCommands: Bad Request")

    relay.api = {b.id: SimpleNamespace(call=lambda method, _b=b, **p: fake_call(_b, method, **p)) for b in BOTS}
    relay.register_commands()  # Auntie's failures must not raise
    default = {"type": "default"}
    assert ("Kaypoh", "setMyCommands", default, ["news", "debate", "ask"]) in calls
    assert ("Auntie", "setMyCommands", default, []) in calls and ("Ah Lian", "setMyCommands", default, []) in calls
    assert not [c for c in calls if c[1] == "setMyCommands" and c[2] != default]  # no per-owner lists any more
    assert ("Ah Lian", "deleteMyCommands", {"type": "chat_member", "chat_id": -2, "user_id": 42}, []) in calls
    assert len(calls) == 9  # 3 bots x (1 default + 2 chats x 1 boss deleted)

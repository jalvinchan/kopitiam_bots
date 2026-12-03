"""Tests for kopitiam.sim: input parsing, fake users, isolation paths, fake Telegram. No network."""

import io
from pathlib import Path

from kopitiam.config import DATA_DIR, HERE, LOG_DIR, LOG_PATH, STATE_PATH
from kopitiam.sim.parse import (
    ASK_USER, DEFAULT_USER, FAKE_USERS, SIM_CHAT_ID, Roster, build_update, format_menu, parse_line, sim_paths,
)
from kopitiam.sim.world import Board, FakeTelegram
from helpers import BOTS, K, make_relay


def test_plain_line_is_default_user():
    cmd = parse_line("hello Auntie")
    assert (cmd.kind, cmd.user, cmd.text, cmd.reply_to) == ("chat", DEFAULT_USER, "hello Auntie", 0)


def test_as_prefix_and_reply():
    cmd = parse_line("as Ben: reply 3: yes lah")
    assert (cmd.user, cmd.text, cmd.reply_to) == ("Ben", "yes lah", 3)
    cmd = parse_line("reply 12: ok")
    assert (cmd.user, cmd.text, cmd.reply_to) == (DEFAULT_USER, "ok", 12)


def test_colon_in_message_text_is_kept():
    assert parse_line("as Ben: note: it is late").text == "note: it is late"
    assert parse_line("time: 5pm").text == "time: 5pm"


def test_slash_commands_stay_chat_lines():
    cmd = parse_line("as Boss: /ask who won?")
    assert (cmd.kind, cmd.user, cmd.text) == ("chat", "Boss", "/ask who won?")


def test_controls_and_menu_aliases():
    assert parse_line("!chance 0.5").control == "chance"
    assert parse_line("!chance 0.5").arg == "0.5"
    assert parse_line("help").control == "help"
    assert parse_line("/menu").control == "menu"
    assert parse_line("!nope").kind == "error"
    assert parse_line("   ").kind == "empty"
    assert parse_line("as Ben:").kind == "error"


def test_roster_fake_ids_and_ask_user():
    roster = Roster()
    assert roster.get("ben") == ("Ben", FAKE_USERS["Ben"])
    name, new_id = roster.get("Dana")
    assert roster.get("DANA") == (name, new_id)
    assert new_id not in FAKE_USERS.values()
    assert ASK_USER in FAKE_USERS and DEFAULT_USER != ASK_USER


def test_sim_paths_never_touch_real_state_or_log():
    paths = sim_paths(HERE)
    assert paths.state != STATE_PATH and paths.log != LOG_PATH
    for real in (DATA_DIR, LOG_DIR):
        assert real not in paths.state.parents and real not in paths.log.parents
    assert paths.folder == HERE / "sim"
    assert "/sim/" in (HERE / ".gitignore").read_text().splitlines()


def test_fake_chat_id_is_not_a_real_one():
    assert SIM_CHAT_ID < 0
    assert all(uid < 10_000 for uid in FAKE_USERS.values())


def test_build_update_keeps_identical_lines_apart():
    a, b = build_update(1, 9001, "Alex", "hi"), build_update(2, 9001, "Alex", "hi")
    assert a["message"]["date"] != b["message"]["date"]
    quoted = {"from": {"id": 1}, "text": "yo"}
    assert build_update(3, 9001, "Alex", "hi", quoted)["message"]["reply_to_message"] == quoted


def test_board_numbers_and_quoted():
    board = Board(io.StringIO())
    n = board.add(1, "Kaypoh", "wah")
    assert board.quoted(n) == {"message_id": n, "date": n, "from": {"id": 1, "first_name": "Kaypoh"}, "text": "wah"}
    assert board.quoted(99) is None


def test_fake_telegram_shows_message_poll_reaction_and_menu():
    out = io.StringIO()
    board = Board(out)
    api = FakeTelegram(K, board)
    api.call("sendMessage", chat_id=SIM_CHAT_ID, text="wah")
    api.call("sendPoll", chat_id=SIM_CHAT_ID, question="Who won?", options=[{"text": "A"}, {"text": "B"}])
    api.call("setMessageReaction", chat_id=SIM_CHAT_ID, message_id=1, reaction=[{"type": "emoji", "emoji": "👀"}])
    api.call("setMyCommands", commands=[{"command": "news", "description": "d"}], scope={"type": "default"})
    text = out.getvalue()
    assert "[1] Kaypoh: wah" in text and "POLL: Who won?" in text and "(1) A  (2) B" in text
    assert "Kaypoh reacts 👀 to [1]" in text
    assert api.menus == [("default", [{"command": "news", "description": "d"}])]
    assert format_menu([("Kaypoh", "default", api.menus[0][1])])[0].endswith("/news")


def test_relay_handles_three_bot_copies_once_through_fake_telegram(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, allowed_chat_ids=[SIM_CHAT_ID])
    update = build_update(1, 9001, "Alex", "@auntie_bot hi")
    for bot in BOTS:
        relay.handle_update(update, bot)
    assert sent == ["Auntie"]


def test_build_relay_keeps_only_llm_settings_from_local_config(tmp_path, monkeypatch):
    from kopitiam.sim.world import build_relay

    root = Path(__file__).resolve().parent.parent
    (tmp_path / "config.toml").write_text((root / "config.toml").read_text())
    (tmp_path / "config.local.toml").write_text(
        '[settings]\nallowed_chat_ids = [-1009999999999]\nask_allowed_user_ids = [4242]\n'
        'ask_run_as = "fake-user"\nmax_tokens = 123\n'
    )
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-key")
    paths = sim_paths(tmp_path)
    relay = build_relay(tmp_path, paths, Board(io.StringIO()), env_path=tmp_path / "no.env")
    assert relay.allowed == {SIM_CHAT_ID}
    assert relay.ask_allowed == {FAKE_USERS[ASK_USER]}
    assert relay.ask_run_as == ""  # not copied from the local file
    assert relay.max_tokens == 123  # LLM settings are


def test_sim_menu_shows_the_list_on_kaypohs_bot_only(monkeypatch):
    from kopitiam.sim.__main__ import Sim
    relay, _ = make_relay(monkeypatch, {}, allowed_chat_ids=[SIM_CHAT_ID], news_feeds=[{"name": "N", "url": "u"}])
    relay.kaypoh = K
    out = io.StringIO()
    relay.api = {b.id: FakeTelegram(b, Board(out)) for b in BOTS}
    sim = Sim.__new__(Sim)
    sim.relay, sim.board = relay, Board(out)
    sim.menu()
    text = out.getvalue()
    assert text.count("/news - ") == 1 and "Kaypoh menu for everyone: /news, /debate\n" in text
    assert "/ask" not in text  # this relay has no boss
    assert "Auntie menu" not in text and "Ah Lian menu" not in text and "(none)" not in text


def test_tap_line_is_parsed():
    cmd = parse_line("as Ben: tap 2")
    assert (cmd.kind, cmd.user, cmd.button) == ("tap", "Ben", 2)
    assert parse_line("tap 1").user == DEFAULT_USER
    assert parse_line("tap dancing is fun").kind == "chat"


def test_sim_picker_tap_and_own_topic(monkeypatch):
    from kopitiam.sim.__main__ import Sim

    relay, _ = make_relay(monkeypatch, {}, allowed_chat_ids=[SIM_CHAT_ID], daily_call_cap=0)
    out = io.StringIO()
    board = Board(out)
    relay.api = {b.id: FakeTelegram(b, board) for b in BOTS}
    sim = Sim.__new__(Sim)
    sim.relay, sim.board, sim.roster = relay, board, Roster()
    sim.run(["/debate", "as Ben: tap 4", "as Ben: reply 3: teh vs kopi", "tap 1", "tap 9"])
    text = out.getvalue()
    assert "(tap 4) ✍️ My own topic" in text and "Ben is giving a topic…" in text and "reply box opens" in text
    assert "Topic: teh vs kopi (picked by Ben)" in text and "auntie closed" in text
    assert "(no button 9 to tap)" in text


def test_every_sim_user_is_still_in_the_group_so_polls_work():
    api = FakeTelegram(BOTS[0], Board(io.StringIO()))
    assert api.call("getChatMember", chat_id=SIM_CHAT_ID, user_id=424242)["status"] == "member"  # a name typed by hand

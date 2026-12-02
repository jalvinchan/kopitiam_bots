"""Tests for kopitiam: the "Ask what?" box of a bare /ask. Fake Telegram, no network."""

from datetime import datetime, timedelta

import pytest

from helpers import A, K, L, debate_update
from kopitiam.ask import ASK_NOT_ALLOWED_LINE
from kopitiam.ask_box import ASK_PROMPT, ASK_PROMPT_MENTION, AskBoxes
from test_ask import ask_relay

NOW = datetime(2026, 1, 1, 12, 0)
QUOTED = {"from": {"id": 1}, "date": 905, "text": ASK_PROMPT}


def test_box_takes_one_reply_to_its_own_prompt():
    boxes = AskBoxes()
    boxes.open(-1, 7, 905, NOW)
    assert boxes.awaits(-1, 7, NOW) and not boxes.awaits(-1, 8, NOW) and not boxes.awaits(-2, 7, NOW)
    for quoted in ({}, {**QUOTED, "date": 906}, {**QUOTED, "text": "other"}, {**QUOTED, "from": {"id": 2}}):
        assert not boxes.take(-1, 7, quoted, 1, NOW)
    assert not boxes.take(-1, 8, QUOTED, 1, NOW)
    assert boxes.take(-1, 7, QUOTED, 1, NOW)
    assert not boxes.take(-1, 7, QUOTED, 1, NOW)


def test_box_closes_after_ten_minutes():
    boxes = AskBoxes()
    boxes.open(-1, 7, 905, NOW)
    later = NOW + timedelta(minutes=10)
    assert not boxes.awaits(-1, 7, later) and not boxes.take(-1, 7, QUOTED, 1, later)
    boxes.expire(later)
    assert boxes.boxes == {}


def open_box(monkeypatch, text="/ask"):
    relay, calls, _, runs, threads = ask_relay(monkeypatch)
    chatted = []
    relay.reply = lambda bot, *a, **k: chatted.append(bot.name)
    relay.chance = 1.0  # any routed message gets a jump-in
    relay.handle_update(debate_update(1, text), K)
    [(name, method, params)] = calls
    date = relay.ask_boxes.boxes[-1, 7][1]
    calls.clear()
    return relay, calls, threads, chatted, (name, params), date


def answer(i, text, date, user_id=7):
    update = debate_update(i, text)
    update["message"]["from"]["id"] = user_id
    update["message"]["reply_to_message"] = {"from": {"id": K.bot_id}, "date": date, "text": ASK_PROMPT}
    return update


@pytest.mark.parametrize("text", ["/ask", "/ask@auntie_bot"])
def test_bare_ask_from_the_boss_opens_a_selective_box_that_mentions_them(monkeypatch, text):
    _, _, threads, _, (name, params), _ = open_box(monkeypatch, text)
    assert name == "Kaypoh" and params["text"] == ASK_PROMPT and ASK_PROMPT.startswith(ASK_PROMPT_MENTION)
    assert params["reply_markup"] == {"force_reply": True, "selective": True}
    [entity] = params["entities"]
    assert (entity["type"], entity["offset"], entity["length"]) == ("text_mention", 0, len(ASK_PROMPT_MENTION))
    assert entity["user"]["id"] == 7
    assert threads == []


def test_bare_ask_from_anyone_else_gets_the_boss_only_line_and_no_box(monkeypatch):
    relay, calls, *_ = ask_relay(monkeypatch)
    update = debate_update(1, "/ask")
    update["message"]["from"]["id"] = 99
    relay.handle_update(update, K)
    assert [p["text"] for _, m, p in calls if m == "sendMessage"] == [ASK_NOT_ALLOWED_LINE.format(boss="boss")]
    assert relay.ask_boxes.boxes == {}


@pytest.mark.parametrize("order", ["host last", "host first"])
def test_the_boss_reply_runs_ask_once_and_is_never_chat(monkeypatch, order):
    relay, calls, threads, chatted, _, date = open_box(monkeypatch)
    bare = debate_update(2, "is  Kaypoh\nnosy")
    copies = [(bare, A), (bare, L), (answer(2, "is  Kaypoh\nnosy", date), K)]
    if order == "host first":
        copies.reverse()
    for update, bot in copies:
        relay.handle_update(update, bot)
    assert chatted == [] and relay.pickers.held == {}
    [(_, args)] = threads
    assert args == (-1, "is Kaypoh nosy")
    assert [p["text"] for _, _, p in calls] == ["kaypoh wait"]


def test_a_reply_with_reply_info_only_in_a_late_copy_still_runs_ask(monkeypatch):
    relay, _, threads, _, _, date = open_box(monkeypatch)
    relay.chance = 0.0
    relay.handle_update(debate_update(2, "who is PM"))  # no poller, so nothing is held
    relay.handle_update(answer(2, "who is PM", date), K)
    relay.handle_update(answer(2, "who is PM", date), K)
    assert [args for _, args in threads] == [(-1, "who is PM")]


def test_someone_elses_reply_to_the_box_is_normal_chat(monkeypatch):
    relay, _, threads, chatted, _, date = open_box(monkeypatch)
    relay.handle_update(answer(2, "who is PM", date, user_id=9), K)
    assert chatted == ["Kaypoh"] and threads == [] and relay.ask_boxes.boxes


def test_both_boxes_open_a_plain_message_waits_for_both_hosts(monkeypatch):
    relay, _, threads, chatted, _, _ = open_box(monkeypatch)
    relay.handle_update(debate_update(2, "/debate"), K)
    relay.handle_update(debate_update(2, "/debate"), A)  # both hosts delivered: the picker is posted
    picker = list(relay.pickers.pickers.values())[-1]
    relay.pickers.tap(-1, picker.message_id, "debate:own", 7, False, relay.now())
    plain = debate_update(3, "Ah Lian you there")
    relay.handle_update(plain, K)
    relay.handle_update(plain, L)
    assert chatted == []
    relay.handle_update(plain, A)
    assert chatted[0] == "Ah Lian" and chatted.count("Ah Lian") == 1 and threads == []


def test_timer_drops_an_old_box_and_its_reply_is_then_chat(monkeypatch):
    relay, calls, threads, chatted, _, date = open_box(monkeypatch)
    at = relay.now() + timedelta(minutes=11)
    relay.clock = lambda tz: at
    relay.close_expired_pickers()
    assert relay.ask_boxes.boxes == {} and calls == []
    relay.handle_update(answer(2, "who is PM", date), K)
    assert chatted == ["Kaypoh"] and threads == []

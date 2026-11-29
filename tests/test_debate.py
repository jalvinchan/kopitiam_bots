"""Tests for kopitiam: debate. No network."""

import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.debate import DEBATE_HINT, parse_debate
from helpers import K, A, L, BOTS, USERNAMES, debate_relay, debate_update



def test_parse_debate():
    assert parse_debate("/debate kopi vs teh", USERNAMES) == "kopi vs teh"
    assert parse_debate("/debate@Auntie_Bot  pineapple on pizza\n ok", USERNAMES) == "pineapple on pizza ok"
    assert parse_debate("/debate@other_bot kopi", USERNAMES) is None
    assert parse_debate("/debate", USERNAMES) == ""
    assert parse_debate("/debate@auntie_bot", USERNAMES) == ""
    assert parse_debate("/debate@other_bot", USERNAMES) is None
    assert parse_debate("let's /debate kopi", USERNAMES) is None
    assert parse_debate("/debatexyz kopi", USERNAMES) is None


def test_debate_runs_three_rounds_in_turn_then_who_won_poll(monkeypatch):
    K.polls = True
    relay, calls = debate_relay(monkeypatch)
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "my side"
    relay.debating.add(-1)
    relay.run_debate(-1, "kopi vs teh")
    speakers = [n for n, m, _ in calls if m == "sendMessage"]
    assert speakers == ["Kaypoh", "Auntie", "Ah Lian"] * 3
    assert relay.budget.calls[-1] == 9
    assert "round 1 of 3" in prompts[0] and "round 3 of 3" in prompts[-1] and "kopi vs teh" in prompts[0]
    assert prompts[-1].count("my side") >= 8  # sees the debate so far
    name, method, poll = calls[-1]
    assert (name, method) == ("Kaypoh", "sendPoll")
    assert poll["question"] == "Who won?" and [o["text"] for o in poll["options"]] == ["Kaypoh", "Auntie", "Ah Lian"]
    assert -1 not in relay.debating


def test_debate_command_starts_one_and_second_gets_wait_line(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    started = []
    monkeypatch.setattr(relay, "run_debate", lambda chat_id, topic: started.append(topic))  # stays "running"
    relay.handle_update(debate_update(1, "/debate kopi vs teh"), K)
    assert relay.debating == {-1} and calls == []
    relay.handle_update(debate_update(2, "/debate@auntie_bot teh vs kopi"), K)
    assert [(m, p["text"]) for _, m, p in calls] == [("sendMessage", "wait lah")]


def test_bare_debate_gets_one_fixed_hint_from_kaypoh(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    relay.complete = lambda *a: pytest.fail("no LLM call expected")
    relay.handle_update(debate_update(1, "/debate"), K)
    assert [(n, m, p["text"]) for n, m, p in calls] == [("Kaypoh", "sendMessage", DEBATE_HINT)]
    assert relay.debating == set()


def test_debate_refused_when_fewer_than_nine_calls_left(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    monkeypatch.setattr(relay, "run_debate", lambda chat_id, topic: None)
    relay.budget.calls[-1] = relay.budget.daily_cap - 8
    relay.handle_update(debate_update(1, "/debate kopi vs teh"), K)
    assert relay.debating == set()
    assert [p["text"] for _, _, p in calls] == ["too tired"]
    assert relay.budget.calls[-1] == relay.budget.daily_cap - 8  # the refusal costs no call
    relay.budget.calls[-1] = relay.budget.daily_cap - 9
    relay.handle_update(debate_update(2, "/debate teh"), K)
    assert relay.debating == {-1}


def test_debate_off_is_a_normal_message(monkeypatch):
    relay, calls = debate_relay(monkeypatch, debate=False)
    relay.handle_update(debate_update(1, "/debate kopi"), K)
    assert relay.debating == set()


def test_reply_at_cap_is_silent_and_other_group_still_replies(monkeypatch):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=1)
    relay.generate = lambda bot, chat_id, instruction=None: "hi"
    relay.reply(K, -1)
    assert relay.reply(K, -1) is None  # group -1 is at its cap: nothing here; callers say the closed line
    relay.reply(K, -2)  # other group still works
    assert [(p["chat_id"], p["text"]) for _, _, p in calls] == [(-1, "hi"), (-2, "hi")]


def test_debate_when_closed_is_aunties_closed_line_every_time(monkeypatch):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=0)
    relay.handle_update(debate_update(1, "/debate kopi vs teh"), K)
    relay.handle_update(debate_update(2, "/debate teh"), K)
    assert [(n, p["text"]) for n, _, p in calls] == [("Auntie", "auntie closed")] * 2
    assert relay.debating == set()



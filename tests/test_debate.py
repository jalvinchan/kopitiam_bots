"""Tests for kopitiam: debate. No network."""

import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.debate import build_plan, clean_topic, is_open_question, is_topic, parse_debate, parse_sides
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


def test_a_long_topic_is_cut_at_a_word_boundary():
    assert clean_topic("x" * 200) == "x" * 200
    assert clean_topic("abcd " * 60) == "abcd " * 39 + "abcd…"  # 200 characters
    assert clean_topic("a" * 197 + " bc def") == "a" * 197 + "…"  # "bc" ends past the room for "…"
    assert clean_topic("x" * 300) == "x" * 199 + "…"


@pytest.mark.parametrize("text, expected", [
    ("teh", True), ("K9s", True), ("a b", True), ("ok", False), ("??", False), ("?!?!", False), ("🔥🔥🔥", False), ("", False),
])
def test_is_topic(text, expected):
    assert is_topic(text) is expected


def plan_for(topic, seed=1):
    import random
    return build_plan(topic, K, L, A, random.Random(seed))


def test_parse_sides():
    assert parse_sides("kopi vs teh") == ("kopi", "teh")
    assert parse_sides("Kopi VS. teh?") == ("Kopi", "teh")
    assert parse_sides("kopi or teh") == ("kopi", "teh")
    assert parse_sides("kopi/teh") == ("kopi", "teh")
    assert parse_sides("pineapple on pizza") is None
    assert parse_sides("kopi vs ") is None
    assert parse_sides("x vs " + "y" * 61) is None


@pytest.mark.parametrize("topic, sides", [
    ("Who makes better drinks, kopi stall or teh stall?", ("kopi stall", "teh stall")),
    ("Which is nicer: prata or thosai", ("prata", "thosai")),
    ("Kopi or teh, which is better?", ("Kopi", "teh")),
    ("If it rains, bus or taxi", ("bus", "taxi")),
])
def test_parse_sides_leaves_out_the_question_around_the_options(topic, sides):
    assert parse_sides(topic) == sides
    assert plan_for(topic).poll[1] == list(sides)


@pytest.mark.parametrize("topic", [
    "Who will win the race",
    "Which hawker stall is the best?",
    "If the lift breaks, who will climb first",
    "If the lift breaks who will climb first",
    "If the cat or the dog gets lost, who will find it",
    "Where to eat tonight",
    "Which is nicer prata or thosai",
    "Is it better to walk or cycle",
])
def test_open_question_asks_each_debater_for_a_different_answer(topic):
    assert parse_sides(topic) is None and is_open_question(topic)
    plan = plan_for(topic)
    first, second = plan.turns[0][0], plan.turns[1][0]
    assert {first.name, second.name} == {"Kaypoh", "Ah Lian"}
    assert [bot for bot, _ in plan.turns] == [first, second, first, second]
    assert plan.opening == f"Okay, {first.name} and {second.name} each pick a different answer. Two rounds. Start!"
    assert plan.poll is None
    for bot, instruction in plan.turns:
        assert "yes" not in instruction and "AGAINST" not in instruction
        expected = "one answer of your own" if bot is first else f"a different answer from {first.name}'s"
        assert f"Your side: {expected}" in instruction
    assert "each argued their own answer" in plan.verdict[1]


@pytest.mark.parametrize("topic", [
    "pineapple on pizza", "Is the new lift slow", "Is queueing worth it or not", "Should shops open 24/7",
    "A person who naps is lazy", "What if lunch is free", "Long queue: worth it?",
])
def test_yes_no_topic_keeps_yes_and_no(topic):
    assert not is_open_question(topic)
    assert " says yes, " in plan_for(topic).opening


def test_either_debater_may_speak_first_on_an_open_question():
    assert {plan_for("who will win", seed).turns[0][0].name for seed in range(20)} == {"Kaypoh", "Ah Lian"}


@pytest.mark.parametrize("topic, sides", [
    ("kopi / teh", ("kopi", "teh")),
    ("Lunch: prata or thosai", ("prata", "thosai")),
    ("Poll: which is nicer, prata or thosai", ("prata", "thosai")),
    ("24/7 shops or early closing", ("24/7 shops", "early closing")),
])
def test_slash_and_label_rules_for_sides(topic, sides):
    assert parse_sides(topic) == sides


@pytest.mark.parametrize("topic", ["Open 24/7", "Is a 1/2 price sale worth it", "kopi /teh"])
def test_a_slash_in_a_number_or_with_one_space_does_not_split(topic):
    assert parse_sides(topic) is None


@pytest.mark.parametrize("topic", [
    "kopi vs teh vs milo", "prata, thosai or naan", "prata, thosai, or naan", "kopi/teh/milo", "Lunch: rice or noodle or bread",
])
def test_three_or_more_options_use_the_open_opening(topic):
    assert parse_sides(topic) is None and is_open_question(topic)
    assert "each pick a different answer" in plan_for(topic).opening


def test_two_sided_plan_gives_each_arguer_one_side_and_repeats_it_every_turn():
    plan = plan_for("kopi vs teh")
    sides = {}
    for bot, instruction in plan.turns:
        assert "kopi vs teh" in instruction and "round " in instruction and "Argue only your own side" in instruction
        own = instruction.split("Your side: ")[1].split(" (the other")[0]
        sides.setdefault(bot.name, set()).add(own)
    assert [b.name for b, _ in plan.turns] == ["Kaypoh", "Ah Lian"] * 2
    assert all(len(v) == 1 for v in sides.values()) and sides["Kaypoh"] != sides["Ah Lian"]
    assert {next(iter(v)) for v in sides.values()} == {'"kopi"', '"teh"'}
    assert "Open with your case" in plan.turns[0][1] and "Answer the other one's last line" in plan.turns[1][1]
    assert "Answer the other one's last line" in plan.turns[2][1] and "Answer the other one's last line" in plan.turns[3][1]
    assert ["round 1 of 2" in i for _, i in plan.turns] == [True, True, False, False]


def test_opening_names_who_has_which_side_and_sides_are_random():
    openings = {plan_for("kopi vs teh", seed).opening for seed in range(20)}
    assert openings == {
        "Okay, Kaypoh says kopi, Ah Lian says teh. Two rounds, then you all vote. Start!",
        "Okay, Ah Lian says kopi, Kaypoh says teh. Two rounds, then you all vote. Start!",
    }
    plan = plan_for("kopi vs teh")
    kaypoh_side = plan.turns[0][1].split("Your side: ")[1].split(" (")[0].strip('"')
    assert f"Kaypoh says {kaypoh_side}" in plan.opening  # the opening and the turns agree


def test_two_sided_plan_ends_with_aunties_verdict_and_a_poll_of_the_two_sides():
    plan = plan_for("kopi vs teh")
    assert plan.verdict[0] is A and "host and judge" in plan.verdict[1] and "kopi vs teh" in plan.verdict[1]
    assert plan.poll == ("Kopi or teh?", ["kopi", "teh"])


@pytest.mark.parametrize("topic", ["kopi vs teh", "pineapple on pizza", "who will win"])
def test_verdict_is_on_this_debate_only_and_may_be_a_draw(topic):
    instruction = plan_for(topic).verdict[1]
    assert "only the arguments made since your opening line" in instruction
    assert "earlier debates does not count" in instruction and "call a draw" in instruction


def test_one_sided_plan_is_for_against_and_has_no_poll():
    plan = plan_for("pineapple on pizza")
    assert [b.name for b, _ in plan.turns] == ["Kaypoh", "Ah Lian"] * 2
    assert 'FOR "pineapple on pizza"' in plan.turns[0][1] + plan.turns[1][1]
    assert plan.poll is None and plan.verdict[0] is A


@pytest.mark.parametrize("topic", [
    "kopi vs teh", "Who is better, kopi or teh", "Pineapple on pizza", "Who will win the race", "How to cook rice",
    "Why queue?", "Long queue: worth it?", "kopi vs teh vs milo",
])
def test_only_a_two_sided_topic_has_a_poll_and_its_options_match_the_opening(topic):
    plan = plan_for(topic)
    if parse_sides(topic):
        x, y = plan.poll[1]
        assert (x, y) == parse_sides(topic) and f"says {x}," in plan.opening and f"says {y}." in plan.opening
        assert "then you all vote" in plan.opening
    else:
        assert plan.poll is None and "vote" not in plan.opening


def test_the_longest_poll_fits_telegrams_limits():
    question, options = plan_for("a" * 60 + " vs " + "b" * 60).poll
    assert len(question) <= 300 and 2 <= len(options) <= 10 and all(1 <= len(o) <= 100 for o in options)


def test_yes_and_no_are_handed_out_at_random_and_the_whole_plan_agrees():
    openings = set()
    for seed in range(20):
        plan = plan_for("pineapple on pizza", seed)
        openings.add(plan.opening)
        sides = {bot.name: instruction.split("Your side: ")[1].split(' "')[0] for bot, instruction in plan.turns}
        yes, no = sorted(sides, key=lambda name: sides[name] != "FOR")
        assert (sides[yes], sides[no]) == ("FOR", "AGAINST")
        assert plan.opening == f"Okay, {yes} says yes, {no} says no. Two rounds. Start!"
        assert f"{yes} was for it, {no} was against it" in plan.verdict[1]
    assert len(openings) == 2


def test_debate_runs_two_rounds_then_verdict_then_poll_for_two_sides(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "my side"
    relay.debating.add(-1)
    relay.run_debate(-1, plan_for("kopi vs teh"))
    assert [(n, m) for n, m, _ in calls] == (
        [("Kaypoh", "sendMessage"), ("Ah Lian", "sendMessage")] * 2 + [("Auntie", "sendMessage"), ("Auntie", "sendPoll")]
    )
    assert len(prompts) == 5 and relay.budget.calls[-1] == 5
    assert "round 1 of 2" in prompts[0] and "round 2 of 2" in prompts[3] and "host and judge" in prompts[4]
    poll = calls[-1][2]
    assert poll["question"] == "Kopi or teh?" and [o["text"] for o in poll["options"]] == ["kopi", "teh"]
    assert -1 not in relay.debating


@pytest.mark.parametrize("topic", ["pineapple on pizza", "who will win"])
def test_debate_without_two_sides_ends_with_the_verdict_and_no_poll(monkeypatch, topic):
    relay, calls = debate_relay(monkeypatch)
    relay.complete = lambda model, system, prompt: "ok"
    relay.run_debate(-1, plan_for(topic))
    assert [m for _, m, _ in calls] == ["sendMessage"] * 5
    assert calls[-1][0] == "Auntie"


@pytest.mark.parametrize("cap", [2, 4])  # after round 1, and just before the verdict
def test_debate_stops_when_the_cap_is_reached_midway(monkeypatch, caplog, cap):
    caplog.set_level("INFO", logger="kopitiam")
    relay, calls = debate_relay(monkeypatch, daily_call_cap=cap)
    relay.complete = lambda model, system, prompt: "ok"
    relay.run_debate(-1, plan_for("kopi vs teh"))
    assert [m for _, m, _ in calls] == ["sendMessage"] * (cap + 1)  # the lines, then the closed line: no poll
    assert (calls[-1][0], calls[-1][2]["text"]) == ("Auntie", "auntie closed")
    assert relay.budget.calls[-1] == cap and relay.debating == set()
    assert "Chat -1 | debate finished" not in caplog.messages


def test_debate_turn_that_fails_says_the_failed_line(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    relay.complete = lambda model, system, prompt: (_ for _ in ()).throw(RuntimeError("down"))
    relay.run_debate(-1, plan_for("pineapple on pizza"))
    assert [p["text"] for _, m, p in calls if m == "sendMessage"][:2] == ["kaypoh failed", "ahlian failed"]


def test_debate_command_auntie_opens_then_runs_and_second_gets_her_wait_line(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    started = []
    monkeypatch.setattr("threading.Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: started.append(args)))
    relay.handle_update(debate_update(1, "/debate kopi vs teh"), K)
    assert relay.debating == {-1} and len(started) == 1 and started[0][1].poll is not None
    assert [(n, m) for n, m, _ in calls] == [("Auntie", "sendMessage")] and "Two rounds, then you all vote" in calls[0][2]["text"]
    relay.handle_update(debate_update(2, "/debate@auntie_bot teh vs kopi"), K)
    assert [(n, p["text"]) for n, _, p in calls][1:] == [("Auntie", "wait lah")]


def test_debate_refused_when_fewer_than_five_calls_left(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    monkeypatch.setattr(relay, "run_debate", lambda chat_id, plan: None)
    relay.budget.calls[-1] = relay.budget.daily_cap - 4
    relay.handle_update(debate_update(1, "/debate kopi vs teh"), K)
    assert relay.debating == set()
    assert [(n, p["text"]) for n, _, p in calls] == [("Auntie", "too tired")]
    assert relay.budget.calls[-1] == relay.budget.daily_cap - 4  # the refusal costs no call
    relay.budget.calls[-1] = relay.budget.daily_cap - 5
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


def test_debate_that_uses_the_last_five_calls_still_posts_the_verdict_and_poll(monkeypatch):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=5)
    relay.complete = lambda model, system, prompt: "ok"
    relay.run_debate(-1, plan_for("kopi vs teh"))
    assert [m for _, m, _ in calls] == ["sendMessage"] * 5 + ["sendPoll"]


def test_no_poll_when_the_verdict_call_fails(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    relay.complete = lambda model, system, prompt: "" if "host and judge" in prompt else "ok"
    relay.run_debate(-1, plan_for("kopi vs teh"))
    assert "sendPoll" not in [m for _, m, _ in calls]
    assert calls[-1][2]["text"] == "auntie failed"


@pytest.mark.parametrize("verdict, logged", [("a draw", True), ("", False)])
@pytest.mark.parametrize("topic", ["kopi vs teh", "pineapple on pizza"])
def test_debate_finished_is_logged_only_when_the_verdict_was_posted(monkeypatch, caplog, topic, verdict, logged):
    caplog.set_level("INFO", logger="kopitiam")
    relay, _ = debate_relay(monkeypatch)
    relay.complete = lambda model, system, prompt: verdict if "host and judge" in prompt else "ok"
    relay.run_debate(-1, plan_for(topic))
    assert ("Chat -1 | debate finished" in caplog.messages) is logged

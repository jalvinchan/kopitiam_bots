"""Tests for kopitiam: relay. No network."""

import pytest
from types import SimpleNamespace
from datetime import datetime
from kopitiam.routing import decide_responders, reply_reason, chain_targets
from kopitiam.characters import now_line, part_of_day, reply_label
from helpers import K, A, L, BOTS, FixedRng, names, make_relay, debate_relay, debate_update


def pick_responders(*args, **kwargs):
    return decide_responders(*args, **kwargs).bots


# --- one human message seen by every bot's poller ---


def update_for_poller(message_id):
    """Same human message as one bot's getUpdates delivers it (message_id differs per bot)."""
    return {"message": {
        "message_id": message_id, "date": 1000, "text": "@auntie_bot what do you think of ah lian?",
        "chat": {"id": -1, "type": "group"}, "from": {"id": 7, "is_bot": False, "first_name": "Ali"},
    }}


def test_three_pollers_one_message_replies_once_within_cap(monkeypatch):
    # Every reply tags the other two bots, so chaining is always possible.
    replies = {
        "Kaypoh": "@auntie_bot @ahlian_bot wah",
        "Auntie": "@kaypoh_bot @ahlian_bot aiyo",
        "Ah Lian": "@kaypoh_bot @auntie_bot eh",
    }
    relay, sent = make_relay(monkeypatch, replies)
    for message_id in (11, 22, 33):
        relay.handle_update(update_for_poller(message_id))
    # direct: Auntie (tag) + Ah Lian (name) = 2, plus max_chain 2
    assert len(sent) <= 4
    assert relay.history.render(-1).count("Ali:") == 1


def test_same_message_id_twice_is_still_handled_once(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    relay.handle_update(update_for_poller(11))
    relay.handle_update(update_for_poller(11))
    assert sent == ["Auntie", "Ah Lian"]


def test_two_different_messages_are_both_handled(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    first = update_for_poller(11)
    second = update_for_poller(12)
    second["message"]["date"] = 1005
    relay.handle_update(first)
    relay.handle_update(second)
    assert len(sent) == 4


# --- group ping ---

GROUP = ("all", "yall")


def test_group_word_pings_everyone_and_reason_is_all():
    got = pick_responders("Hi all !", None, [K, A, L], 0.0, FixedRng(0.99), GROUP)
    assert names(got) == names([K, A, L])
    assert reply_reason("Hi all !", None, K, GROUP) == "all"
    assert names(pick_responders("all good", None, [K, A, L], 0.0, FixedRng(0.99), GROUP)) == names([K, A, L])


def test_group_word_variants_and_whole_word_only():
    for text in ("hey YALL", "hey y'all", "hey y\u2019all", "ALL of you"):
        assert len(pick_responders(text, None, [K, A, L], 0.0, FixedRng(0.99), GROUP)) == 3
    for text in ("small talk", "ball", "yallah"):
        assert pick_responders(text, None, [K, A, L], 0.0, FixedRng(0.99), GROUP) == []


def test_group_word_in_bot_line_pings_nobody(monkeypatch):
    # Bot line has "all" but names nobody: chain_targets must find nobody.
    assert chain_targets("hello all of you", K, [K, A, L], 2) == []
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "hi all!", "Auntie": "hi all!", "Ah Lian": "hi all!"})
    relay.group_aliases = GROUP
    relay.handle_update({"message": {
        "message_id": 1, "date": 1, "text": "Hi all !",
        "chat": {"id": -1, "type": "group"}, "from": {"id": 7, "is_bot": False, "first_name": "Ali"},
    }})
    assert sorted(sent) == ["Ah Lian", "Auntie", "Kaypoh"]  # all three, once each, in random order


def test_now_line_and_part_of_day_with_fixed_clock():
    from zoneinfo import ZoneInfo

    sunday = datetime(2026, 11, 29, 13, 5, tzinfo=ZoneInfo("Asia/Singapore"))
    assert now_line(sunday) == "Now: Sunday 29 Nov, 1:05 pm (afternoon), Singapore time"
    # 12-hour clock: '22:12' was once misread as '22 past 11'
    assert now_line(sunday.replace(hour=22, minute=12)) == "Now: Sunday 29 Nov, 10:12 pm (night), Singapore time"
    assert now_line(sunday.replace(hour=0, minute=7)).startswith("Now: Sunday 29 Nov, 12:07 am (late night)")
    assert now_line(sunday.replace(hour=12, minute=0)).startswith("Now: Sunday 29 Nov, 12:00 pm (lunchtime)")
    assert now_line(datetime(2026, 11, 29, 9, 30)) == "Now: Sunday 29 Nov, 9:30 am (morning)"  # no zone: no place
    hours = {0: "late night", 4: "late night", 5: "morning", 10: "morning", 11: "lunchtime", 12: "lunchtime",
             13: "afternoon", 17: "afternoon", 18: "evening", 20: "evening", 21: "night", 23: "night"}
    assert {h: part_of_day(sunday.replace(hour=h)) for h in hours} == hours


def test_every_prompt_carries_the_local_time(monkeypatch):
    from zoneinfo import ZoneInfo

    relay, _ = make_relay(monkeypatch, {})
    relay.clock = lambda tz: datetime(2026, 11, 29, 23, 40, tzinfo=tz)
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "hi"
    relay.generate(K, -1)
    relay.generate(K, -1, "Some instruction.")
    assert all("Now: Sunday 29 Nov, 11:40 pm (night), Singapore time\n" in p for p in prompts)
    assert "Now:" in open(__import__("kopitiam.characters", fromlist=["HERE"]).HERE / "personas" / "_shared.md").read()


def reply_update(quoted):
    update = update_for_poller(11)
    update["message"]["text"] = "lol true"
    update["message"]["reply_to_message"] = quoted
    return update


def test_reply_to_bot_puts_quote_in_history(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    relay.handle_update(reply_update({"text": "aiyo so expensive", "from": {"id": 2, "is_bot": True}}))
    assert relay.history.render(-1) == '[Thu 1 Jan 7:46 am] Ali (replying to Auntie: "aiyo so expensive"): lol true'


def test_reply_to_human_uses_first_name(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    relay.handle_update(reply_update({"text": "hello", "from": {"id": 9, "first_name": "Bob"}}))
    assert relay.history.render(-1) == '[Thu 1 Jan 7:46 am] Ali (replying to Bob: "hello"): lol true'


def test_reply_quote_is_trimmed_and_flattened():
    label = reply_label("Ali", {"text": "a\n" + "b" * 300, "from": {"id": 9, "first_name": "Bob"}}, BOTS)
    assert label == 'Ali (replying to Bob: "a ' + "b" * 198 + '...")'


def test_plain_message_has_no_reply_label():
    assert reply_label("Ali", {}, BOTS) == "Ali"


def test_late_copy_with_reply_info_makes_that_bot_answer_once(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    plain = reply_update({})
    del plain["message"]["reply_to_message"]  # Kaypoh's poller: no reply info
    relay.handle_update(plain)
    assert sent == []
    relay.handle_update(reply_update({"text": "see you at 2am", "from": {"id": 2, "is_bot": True}}))  # Auntie's poller
    relay.handle_update(reply_update({"text": "see you at 2am", "from": {"id": 2, "is_bot": True}}))
    assert sent == ["Auntie"]
    assert relay.history.render(-1) == '[Thu 1 Jan 7:46 am] Ali (replying to Auntie: "see you at 2am"): lol true'


def test_late_copy_does_not_double_reply_when_first_copy_had_it(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    with_reply = reply_update({"text": "x", "from": {"id": 2, "is_bot": True}})
    plain = reply_update({})
    del plain["message"]["reply_to_message"]
    relay.handle_update(with_reply)
    relay.handle_update(plain)
    assert sent == ["Auntie"]


def late_reply_copies(relay, text):
    """First copy (Kaypoh's poller) has no reply info; the late copy (Auntie's poller) replies to Kaypoh."""
    first = debate_update(1, text)["message"]
    relay.handle_update({"message": dict(first, message_id=101)}, A)
    late = dict(first, message_id=102, reply_to_message={"from": {"id": K.bot_id}, "text": "an answer"})
    relay.handle_update({"message": late}, K)


@pytest.mark.parametrize("text", ["/ask who is PM", "/ask@kaypoh_bot who is PM", "/news", "/debate kopi vs teh"])
def test_command_late_copy_replying_to_a_character_gets_no_chat_reply(monkeypatch, text):
    relay, calls = debate_relay(monkeypatch, ask_allowed_user_ids=[7], news_feeds=[{"name": "N", "url": "u"}])
    relay.generate = lambda *a, **k: pytest.fail("a command must not reach chat")
    monkeypatch.setattr("threading.Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: None))
    late_reply_copies(relay, text)
    assert not [c for c in calls if c[0] == "Kaypoh" and c[2].get("text") and "an answer" in c[2]["text"]]


@pytest.mark.parametrize("text, extra", [
    ("/ask tell me more around there", {}),
    ("/ask tell me more around there", {"user_msgs_per_min": 0}),  # dropped by the rate limit
    ("/ask tell me more around there", {"daily_call_cap": 0}),
    ("/ask", {}),  # opens the box
    ("/start", {}),  # a command we do not know
])
def test_command_seen_twice_without_then_once_with_reply_info_never_reaches_chat(monkeypatch, text, extra):
    # The order seen in a live double reply: two copies without reply info, then one that replies to Kaypoh.
    relay, calls = debate_relay(monkeypatch, ask_allowed_user_ids=[7], jump_in_chance=1.0, **extra)
    relay.generate = lambda *a, **k: pytest.fail("a command must not reach chat")
    monkeypatch.setattr("threading.Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: None))
    bare = debate_update(1, text)["message"]
    relay.handle_update({"message": dict(bare, message_id=101)}, A)
    relay.handle_update({"message": dict(bare, message_id=102)}, L)
    posted = len(calls)
    quoted = {"from": {"id": K.bot_id}, "text": "an answer"}
    relay.handle_update({"message": dict(bare, message_id=103, reply_to_message=quoted)}, K)
    assert [m for _, m, _ in calls[posted:] if m == "sendMessage"] == []


def test_plain_text_late_copy_reply_to_a_character_still_gets_a_chat_reply(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "k", "Auntie": "a", "Ah Lian": "l"})
    late_reply_copies(relay, "really? tell me more")
    assert sent == ["Kaypoh"]


def test_is_command():
    from kopitiam.routing import is_command
    assert all(is_command(t) for t in ("/ask hi", "/ask", " /news@kaypoh_bot", "/debate a vs b"))
    assert not any(is_command(t) for t in ("hello /ask", "ask /news", "//", "/ 1", "http://x"))


def test_instruction_reaches_the_prompt(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append(prompt) or "hi"
    relay.generate(SimpleNamespace(id="auntie", name="Auntie", model="m", persona="p", text_emojis=()), -1, "The chat has been quiet; start a conversation.")
    assert "next message. The chat has been quiet; start a conversation. Reply with" in seen[0]


def test_repeat_reminder_sits_just_before_the_final_instruction(monkeypatch):
    from kopitiam.llm import REPEAT_REMINDER, REPLY_LENGTH_RULE
    relay, _ = make_relay(monkeypatch, {})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append(prompt) or "hi"
    relay.generate(SimpleNamespace(id="auntie", name="Auntie", model="m", persona="p", text_emojis=()), -1)
    lines = seen[0].splitlines()
    assert lines[-2] == f"{REPEAT_REMINDER} {REPLY_LENGTH_RULE}"
    assert lines[-1].startswith("Write Auntie's next message.")


def test_bot_by_id_finds_the_fixed_roles_and_falls_back_to_the_first(monkeypatch):
    from kopitiam.characters import bot_by_id
    assert bot_by_id(BOTS, "auntie") is A and bot_by_id(BOTS, "nobody") is BOTS[0]


# --- who answers, through the relay ---


def human_update_text(i, text):
    update = debate_update(i, text)
    return update


def test_named_ah_lian_answers_alone_and_nobody_else_jumps_in(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "k", "Auntie": "a", "Ah Lian": "l"}, jump_in_chance=1.0, group_aliases=["all", "yall"])
    relay.handle_update(human_update_text(1, "Ah Lian, you listen to all the uncles talk meh"), K)
    assert sent == ["Ah Lian"]


def test_jump_in_does_not_repeat_the_same_character(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "k", "Auntie": "a", "Ah Lian": "l"}, jump_in_chance=1.0)
    for i in range(1, 12):
        relay.handle_update(human_update_text(i, f"hello {i}"), K)
    assert len(sent) == 11 and all(a != b for a, b in zip(sent, sent[1:]))


def test_late_copy_reply_does_not_add_a_second_answerer_when_a_name_decided(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "k", "Auntie": "a", "Ah Lian": "l"})
    first = human_update_text(1, "Kaypoh what do you think")
    relay.handle_update(first, K)
    late = {"message": dict(first["message"], reply_to_message={"from": {"id": L.bot_id}, "text": "x"})}
    relay.handle_update(late, A)
    assert sent == ["Kaypoh"]


def test_prompt_has_names_not_handles_and_the_local_time(monkeypatch):
    relay, _ = debate_relay(monkeypatch)
    seen = []
    relay.complete = lambda model, system, prompt: seen.append((system, prompt)) or "ok"
    relay.clock = lambda tz=None: datetime(2026, 11, 29, 22, 22, tzinfo=tz)
    relay.generate(K, -1)
    system, prompt = seen[0]
    assert "@" not in system and "Auntie" in system and "Ah Lian" in system
    assert "Now: Sunday 29 Nov, 10:22 pm (night), Singapore time" in prompt


CHAINING = {"Kaypoh": "Auntie, Ah Lian, you see", "Auntie": "Kaypoh aiyo", "Ah Lian": "Kaypoh eh"}


def test_no_character_follows_on_a_jump_in(monkeypatch):
    relay, sent = make_relay(monkeypatch, CHAINING, jump_in_chance=1.0)
    relay.handle_update(debate_update(1, "nobody named here"), K)
    assert len(sent) == 1


def test_a_chain_still_follows_when_a_human_asked(monkeypatch):
    relay, sent = make_relay(monkeypatch, CHAINING, max_chain=1)
    relay.handle_update(debate_update(1, "Kaypoh what do you think"), K)
    assert sent == ["Kaypoh", "Auntie"]

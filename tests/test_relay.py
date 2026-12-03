"""Tests for kopitiam: relay. No network."""

import random
import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.routing import decide_responders, reply_reason, pick_reaction, parse_active_hours, should_open, opener_instruction, chain_targets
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


# --- emoji reactions ---


def test_pick_reaction_uses_own_emoji_and_chance():
    assert pick_reaction(BOTS, 0.15, FixedRng(0.5)) is None
    bot, emoji = pick_reaction(BOTS, 0.15, RollThenRandom(0.0))
    assert emoji == bot.reaction_emojis[0]
    assert pick_reaction([SimpleNamespace(name="x", reaction_emojis=())], 1.0, random.Random(1)) is None


class RollThenRandom(random.Random):
    """First random() is 0.0 (chance passes); the rest is normal."""

    def __init__(self, first):
        super().__init__(1)
        self.first = [first]

    def random(self):
        return self.first.pop() if self.first else super().random()


def test_reaction_goes_through_the_chosen_bots_own_message_id(monkeypatch):
    relay, sent = make_relay(monkeypatch, {}, reactions=True, reaction_chance=1.0)
    relay.rng = random.Random(3)
    calls = []

    class FakeApi:
        def __init__(self, bot):
            self.bot = bot

        def call(self, method, **params):
            calls.append((self.bot.name, method, params))

    relay.api = {b.id: FakeApi(b) for b in BOTS}
    update = {"message": {"message_id": 0, "date": 5, "text": "lol", "chat": {"id": -1, "type": "group"},
                          "from": {"id": 7, "is_bot": False, "first_name": "Ali"}}}
    ids = {"Kaypoh": 11, "Auntie": 22, "Ah Lian": 33}
    for b in BOTS:  # each poller delivers its own copy
        copy = {"message": dict(update["message"], message_id=ids[b.name])}
        relay.handle_update(copy, b)
    assert sent == []  # no reply
    assert len(calls) == 1  # reacts once, not once per copy
    name, method, params = calls[0]
    assert method == "setMessageReaction" and params["message_id"] == ids[name]
    assert params["reaction"][0]["emoji"] in {"Kaypoh": "👀", "Auntie": "👍", "Ah Lian": "💅"}[name]


def test_no_reaction_when_switched_off_or_a_bot_replies(monkeypatch):
    for extra, text in (({"reactions": False}, "lol"), ({"reactions": True, "reaction_chance": 1.0}, "@auntie_bot hi")):
        relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, **extra)
        calls = []
        relay.api = {b.id: SimpleNamespace(call=lambda *a, **k: calls.append(a)) for b in BOTS}
        relay.handle_update({"message": {"message_id": 1, "date": 5, "text": text, "chat": {"id": -1, "type": "group"},
                                         "from": {"id": 7, "is_bot": False, "first_name": "Ali"}}}, K)
        assert calls == []


# --- characters start chats ---

HOURS = parse_active_hours("08:00-23:00")


def test_should_open_needs_quiet_daytime_and_room_under_limit():
    from datetime import time

    assert HOURS == (time(8, 0), time(23, 0))
    noon = datetime(2026, 11, 26, 12, 0)
    long_ago, recent = noon - timedelta(hours=3), noon - timedelta(hours=2, minutes=59)
    assert should_open(noon, long_ago, 3, HOURS, 0, 3)
    assert not should_open(noon, recent, 3, HOURS, 0, 3)
    assert not should_open(noon, long_ago, 3, HOURS, 3, 3)
    assert not should_open(noon.replace(hour=7, minute=59), long_ago, 3, HOURS, 0, 3)
    assert not should_open(noon.replace(hour=23), long_ago, 3, HOURS, 0, 3)


def test_opener_instruction_fits_time_of_day():
    thursday, friday = datetime(2026, 11, 26), datetime(2026, 11, 27)
    assert "morning" in opener_instruction(thursday.replace(hour=9))
    assert "lunch" in opener_instruction(thursday.replace(hour=12))
    assert "afternoon" in opener_instruction(thursday.replace(hour=15))
    assert "evening" in opener_instruction(thursday.replace(hour=20))
    assert "Friday night" in opener_instruction(friday.replace(hour=20))
    assert "evening" in opener_instruction(thursday.replace(hour=20)) and "quiet" in opener_instruction(thursday)


def opener_relay(monkeypatch, now, **extra):
    relay, _ = make_relay(monkeypatch, {}, daily_call_cap=5, **extra)
    relay.clock = lambda tz: now[0].replace(tzinfo=tz)  # naive test times become local times
    relay.last_activity = {-1: relay.now() - timedelta(hours=4)}
    spoken = []

    def fake_reply(bot, chat_id, instruction=None):
        spoken.append((bot.name, instruction))
        relay.last_activity[chat_id] = relay.now()
        return "hi"  # names nobody, so no chain

    monkeypatch.setattr(relay, "reply", fake_reply)
    return relay, spoken


def test_opener_posts_once_with_instruction_and_respects_daily_limit(monkeypatch):
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, spoken = opener_relay(monkeypatch, now, openers_per_day=2)
    relay.maybe_open(-1)
    assert len(spoken) == 1 and "lunch" in spoken[0][1]
    relay.maybe_open(-1)  # chat is not quiet any more
    assert len(spoken) == 1
    for _ in range(3):
        now[0] += timedelta(hours=4) if now[0].hour < 18 else timedelta(minutes=1)
        relay.last_activity[-1] = relay.now() - timedelta(hours=4)
        relay.maybe_open(-1)
    assert len(spoken) == 2  # limit 2 per day


def test_opener_skips_when_daily_cap_is_used_up(monkeypatch):
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, spoken = opener_relay(monkeypatch, now)
    relay.budget.calls[-1] = relay.budget.daily_cap
    relay.maybe_open(-1)
    assert spoken == []


def test_instruction_reaches_the_prompt(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append(prompt) or "hi"
    relay.generate(SimpleNamespace(id="auntie", name="Auntie", model="m", persona="p", text_emojis=()), -1, "The chat has been quiet; start a conversation.")
    assert "next message. The chat has been quiet; start a conversation. Reply with" in seen[0]


def test_repeat_reminder_sits_just_before_the_final_instruction(monkeypatch):
    from kopitiam.llm import LENGTH_RULE, REPEAT_REMINDER
    relay, _ = make_relay(monkeypatch, {})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append(prompt) or "hi"
    relay.generate(SimpleNamespace(id="auntie", name="Auntie", model="m", persona="p", text_emojis=()), -1)
    lines = seen[0].splitlines()
    assert lines[-2] == f"{REPEAT_REMINDER} {LENGTH_RULE}"
    assert lines[-1].startswith("Write Auntie's next message.")


def test_bot_by_id_finds_the_fixed_roles_and_falls_back_to_the_first(monkeypatch):
    from kopitiam.characters import bot_by_id
    assert bot_by_id(BOTS, "auntie") is A and bot_by_id(BOTS, "nobody") is BOTS[0]


# --- closed (daily cap reached) and failure ---


def closed_relay(monkeypatch, **extra):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=0, reactions=True, reaction_chance=1.0, jump_in_chance=1.0, **extra)
    relay.generate = lambda *a, **k: pytest.fail("no LLM call when closed")
    return relay, calls


def say(relay, i, text, poller=K, reply_to=None):
    msg = debate_update(i, text)["message"]
    if reply_to:
        msg["reply_to_message"] = {"from": {"id": reply_to.bot_id}, "text": "hi"}
    for b in ([poller] + [x for x in BOTS if x is not poller]):
        relay.handle_update({"message": dict(msg, message_id=100 * i + b.bot_id)}, b)


def test_closed_named_character_says_closed_line_once_then_reacts_sleepy(monkeypatch):
    relay, calls = closed_relay(monkeypatch)
    clock = [datetime(2026, 11, 29, 10, 0)]
    relay.clock = lambda tz=None: clock[0]
    say(relay, 1, "@auntie_bot hello")
    clock[0] += timedelta(minutes=10)
    say(relay, 2, "Auntie hello again")
    assert [(n, m) for n, m, _ in calls] == [("Auntie", "sendMessage"), ("Auntie", "setMessageReaction")]
    assert calls[0][2]["text"] == "auntie closed"
    assert calls[1][2]["reaction"] == [{"type": "emoji", "emoji": "😴"}] and calls[1][2]["message_id"] == 200 + A.bot_id
    clock[0] += timedelta(minutes=25)  # 35 minutes after the first line
    say(relay, 3, "@auntie_bot still there?")
    assert [(n, m) for n, m, _ in calls][2:] == [("Auntie", "sendMessage")]


def test_closed_reply_and_yall_get_a_sign_of_life_from_the_right_character(monkeypatch):
    relay, calls = closed_relay(monkeypatch, group_aliases=["all", "yall"])
    say(relay, 1, "hmm", reply_to=L)
    say(relay, 2, "hello yall")
    assert [(n, p["text"]) for n, m, p in calls if m == "sendMessage"] == [("Ah Lian", "ahlian closed"), ("Auntie", "auntie closed")]


def test_closed_means_no_jump_in_no_random_reaction_no_opener(monkeypatch):
    relay, calls = closed_relay(monkeypatch)
    say(relay, 1, "nobody named here")
    assert calls == []
    relay.last_activity[-1] = relay.now() - timedelta(hours=9)
    relay.active_hours = (datetime.min.time(), datetime.max.time())
    relay.maybe_open(-1)
    assert calls == []


def test_failed_llm_on_direct_message_says_the_failed_line(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    relay.generate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down"))
    say(relay, 1, "@ahlian_bot hi")
    assert [(n, p["text"]) for n, _, p in calls] == [("Ah Lian", "ahlian failed")]
    relay.generate = lambda *a, **k: ""  # an empty answer counts as a failure
    say(relay, 2, "@ahlian_bot hi again")
    assert [p["text"] for _, _, p in calls] == ["ahlian failed", "ahlian failed"]


def test_network_error_on_direct_message_posts_nothing(monkeypatch, caplog):
    import httpx

    relay, calls = debate_relay(monkeypatch)
    tries = []
    relay.call_provider = lambda *a: tries.append(1) or (_ for _ in ()).throw(httpx.ConnectError("down"))
    monkeypatch.setattr("kopitiam.llm.time.sleep", lambda s: None)
    say(relay, 1, "@ahlian_bot hi")
    assert calls == [] and len(tries) == 3  # first try and two retries, then silence
    assert "nothing posted" in caplog.text


def test_network_error_in_an_opener_posts_nothing(monkeypatch):
    import httpx

    relay, calls = debate_relay(monkeypatch)
    relay.call_provider = lambda *a: (_ for _ in ()).throw(httpx.ReadError("down"))
    monkeypatch.setattr("kopitiam.llm.time.sleep", lambda s: None)
    relay.last_activity[-1] = relay.now() - timedelta(hours=9)
    relay.active_hours = (datetime.min.time(), datetime.max.time())
    relay.maybe_open(-1)
    assert calls == []


def test_failed_llm_in_a_chain_or_opener_stays_silent(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    relay.generate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down"))
    relay.reply(K, -1)  # not direct
    assert calls == []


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


def test_openers_take_turns(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "k", "Auntie": "a", "Ah Lian": "l"})
    relay.active_hours = (datetime.min.time(), datetime.max.time())
    relay.openers_per_day = 99
    for _ in range(4):
        relay.last_activity[-1] = relay.now() - timedelta(hours=9)
        relay.maybe_open(-1)
    assert sent == ["Kaypoh", "Auntie", "Ah Lian", "Kaypoh"]


def test_prompt_has_names_not_handles_and_the_local_time(monkeypatch):
    relay, _ = debate_relay(monkeypatch)
    seen = []
    relay.complete = lambda model, system, prompt: seen.append((system, prompt)) or "ok"
    relay.clock = lambda tz=None: datetime(2026, 11, 29, 22, 22, tzinfo=tz)
    relay.generate(K, -1)
    system, prompt = seen[0]
    assert "@" not in system and "Auntie" in system and "Ah Lian" in system
    assert "Now: Sunday 29 Nov, 10:22 pm (night), Singapore time" in prompt


def test_closed_name_plus_all_gives_the_sign_from_the_named_character(monkeypatch):
    relay, calls = closed_relay(monkeypatch, group_aliases=["all", "yall"])
    say(relay, 1, "Ah Lian and all, hello")
    assert [(n, p["text"]) for n, m, p in calls if m == "sendMessage"] == [("Ah Lian", "ahlian closed")]


def test_cap_runs_out_inside_one_message_the_second_named_character_gives_a_sign(monkeypatch):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=1)
    relay.complete = lambda model, system, prompt: "hi there"
    say(relay, 1, "Kaypoh and Ah Lian, hello")
    assert [(n, p["text"]) for n, m, p in calls if m == "sendMessage"] == [("Kaypoh", "hi there"), ("Ah Lian", "ahlian closed")]


def test_unaddressed_jump_in_that_fails_stays_silent(monkeypatch):
    relay, calls = debate_relay(monkeypatch, jump_in_chance=1.0)
    relay.generate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down"))
    say(relay, 1, "nobody named here")
    assert calls == []


# --- every message gets a sign, even over the per-user rate limit ---


def limited_relay(monkeypatch, **extra):
    relay, calls = debate_relay(monkeypatch, user_msgs_per_min=0, ask_allowed_user_ids=[7], **extra)
    relay.generate = lambda *a, **k: pytest.fail("no LLM call for a dropped message")
    clock = [datetime(2026, 11, 29, 10, 0)]
    relay.clock = lambda tz=None: clock[0]
    relay.test_clock = clock
    return relay, calls


def only_reaction(calls, name, emoji):
    assert [(n, m) for n, m, _ in calls] == [(name, "setMessageReaction")]
    assert calls[0][2]["reaction"] == [{"type": "emoji", "emoji": emoji}]


def only_line(calls, name, text):
    assert [(n, m, p["text"]) for n, m, p in calls] == [(name, "sendMessage", text)]


def test_first_rate_limited_message_gets_the_characters_line_then_reactions(monkeypatch):
    for text, bot, emoji in (("/ask", K, "👀"), ("/debate kopi vs teh", A, "👍"), ("Ah Lian you there?", L, "💅")):
        relay, calls = limited_relay(monkeypatch)
        say(relay, 1, text)
        only_line(calls, bot.name, f"{bot.id} slow down")
        assert relay.debating == set() and not relay.asking
        calls.clear()
        say(relay, 2, text)
        only_reaction(calls, bot.name, emoji)  # the fixed first emoji of its set
        calls.clear()
        say(relay, 3, text)
        only_reaction(calls, bot.name, emoji)  # the same one every time


def test_rate_limit_line_comes_again_after_the_window_and_is_per_user_and_character(monkeypatch):
    relay, calls = limited_relay(monkeypatch)
    say(relay, 1, "/ask")
    calls.clear()
    relay.test_clock[0] += timedelta(seconds=59)
    say(relay, 2, "/ask")
    only_reaction(calls, "Kaypoh", "👀")
    calls.clear()
    say(relay, 3, "/debate kopi vs teh")  # another character has its own first line
    only_line(calls, "Auntie", "auntie slow down")
    calls.clear()
    relay.test_clock[0] += timedelta(seconds=2)  # 61 seconds after the first line
    say(relay, 4, "/ask")
    only_line(calls, "Kaypoh", "kaypoh slow down")
    calls.clear()
    other = debate_update(5, "/ask")["message"]
    other["from"] = dict(other["from"], id=8)  # another user is also over the limit: their own first line
    relay.handle_update({"message": dict(other, message_id=501)}, K)
    only_line(calls, "Kaypoh", "kaypoh slow down")


def test_rate_limited_news_command_speaks_for_kaypoh(monkeypatch):
    relay, calls = limited_relay(monkeypatch, news_feeds=[{"name": "N", "url": "u"}])
    say(relay, 1, "/news")
    only_line(calls, "Kaypoh", "kaypoh slow down")


def test_rate_limited_reply_to_kaypoh_gets_a_sign(monkeypatch):
    relay, calls = limited_relay(monkeypatch)
    say(relay, 1, "haha really meh", reply_to=K)
    only_line(calls, "Kaypoh", "kaypoh slow down")


def test_rate_limited_plain_chat_stays_quiet(monkeypatch):
    relay, calls = limited_relay(monkeypatch)
    say(relay, 1, "just chatting")
    say(relay, 2, "just chatting")
    assert calls == []


def test_rate_limited_reply_seen_only_in_a_late_copy_still_gets_one_sign(monkeypatch):
    relay, calls = limited_relay(monkeypatch)
    msg = debate_update(1, "haha really meh")["message"]
    relay.handle_update({"message": dict(msg, message_id=101)}, A)  # this poller's copy has no reply info
    assert calls == []
    quoted = dict(msg, message_id=102, reply_to_message={"from": {"id": K.bot_id}, "text": "hi"})
    relay.handle_update({"message": quoted}, K)
    relay.handle_update({"message": dict(quoted, message_id=103)}, L)
    only_line(calls, "Kaypoh", "kaypoh slow down")


def test_rate_limited_message_lands_in_history_once_with_no_reply(monkeypatch):
    relay, calls = limited_relay(monkeypatch)
    relay.maybe_update_notes = lambda chat_id: pytest.fail("no notes update for a dropped message")
    say(relay, 1, "Ah Lian you there?")  # every poller delivers a copy
    only_line(calls, "Ah Lian", "ahlian slow down")  # the sign, no LLM reply (generate fails the test)
    human = [line[:2] for line in relay.history.chats[-1] if line[0] == "Ali"]
    assert human == [["Ali", "Ah Lian you there?"]]  # once, though three pollers saw it
    assert "[Thu 1 Jan 7:30 am] Ali: Ah Lian you there?" in relay.history.render(-1)  # the message time
    assert "] Ali: Ah Lian you there?" in relay.history.render_buffer(-1)
    assert relay.counts[-1] == 1 and relay.members[-1] == {"7": "Ali"}


def test_rate_limited_late_copy_with_reply_info_updates_the_speaker_label(monkeypatch):
    relay, calls = limited_relay(monkeypatch)
    msg = debate_update(1, "haha really meh")["message"]
    relay.handle_update({"message": dict(msg, message_id=101)}, A)  # this copy has no reply info
    quoted = dict(msg, message_id=102, reply_to_message={"from": {"id": K.bot_id}, "text": "hi"})
    relay.handle_update({"message": quoted}, K)
    human = [line[0] for line in relay.history.chats[-1] if line[1] == "haha really meh"]
    assert human == ['Ali (replying to Kaypoh: "hi")']


def test_closed_sign_wins_over_the_rate_limit_sign(monkeypatch):
    relay, calls = limited_relay(monkeypatch, daily_call_cap=0)
    say(relay, 1, "/ask")
    only_line(calls, "Kaypoh", "kaypoh closed")  # the closed line, not the rate-limit line
    calls.clear()
    say(relay, 2, "/ask")
    only_reaction(calls, "Kaypoh", "😴")  # within 30 minutes: sleepy reaction, not the fixed rate-limit emoji
    calls.clear()
    relay.test_clock[0] += timedelta(minutes=31)
    say(relay, 3, "/ask")
    only_line(calls, "Kaypoh", "kaypoh closed")


def test_every_command_gets_a_line_after_the_daily_cap(monkeypatch):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=3, news_feeds=[{"name": "N", "url": "u"}], ask_allowed_user_ids=[7])
    relay.budget.calls[-1] = 3
    for i, text in enumerate(("/debate kopi vs teh", "/news", "/ask hi", "/ask", "/debate"), start=1):
        say(relay, i, text)
    assert [(n, p["text"]) for n, _, p in calls] == [
        ("Auntie", "auntie closed"), ("Kaypoh", "kaypoh closed"), ("Kaypoh", "kaypoh closed"),
        ("Kaypoh", "Ask what? Reply here 👇"),  # a bare /ask still opens the box
        ("Auntie", "Debate what? Pick one, or tap ✍️ for your own 👇"),  # a bare command still shows the picker
    ]

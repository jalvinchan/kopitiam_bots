"""Tests for the pure logic only. No network."""

import random
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import tempfile
from pathlib import Path

from kopitiam import parse_ask, ask_command, ask_env, ASK_HINT, ASK_WAIT_LINE, ASK_NOT_ALLOWED_LINE, ASK_CAP_LINE, ASK_BUSY_LINE, ASK_FAILED_LINE, load_state, save_state, members_line, Budget, reply_label, format_now, History, chain_targets, clean_reply, is_named, mentions, pick_provider, DailyCounter, parse_debate, DEBATE_HINT, parse_news, parse_feed, pick_headlines, NEWS_DOWN_LINE, notes_line, parse_notes, opener_instruction, parse_active_hours, parse_poll, should_open, pick_event, pick_reaction, pick_responders, reply_reason, run_chain

K = SimpleNamespace(ask_wait_lines=(),id="kaypoh", name="Kaypoh", username="kaypoh_bot", busy_line="wait lah", refuse_line="too tired", bot_id=1, model="m", persona="p", aliases=("Kaypoh",), reaction_emojis=("👀",))
A = SimpleNamespace(ask_wait_lines=(),id="auntie", name="Auntie", username="auntie_bot", busy_line="wait lah", refuse_line="too tired", bot_id=2, model="m", persona="p", aliases=("Auntie", "Aunty"), reaction_emojis=("👍",))
L = SimpleNamespace(ask_wait_lines=(),id="ahlian", name="Ah Lian", username="ahlian_bot", busy_line="wait lah", refuse_line="too tired", bot_id=3, model="m", persona="p", aliases=("Ah Lian", "Ahlian"), reaction_emojis=("💅",))
BOTS = [K, A, L]


class FixedRng:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value

    def choice(self, items):
        return items[0]


def names(bots):
    return [b.name for b in bots]


# --- who replies ---


def test_mention_is_case_insensitive_and_whole_name():
    assert mentions("hi @Kaypoh_Bot!", "kaypoh_bot")
    assert not mentions("hi @kaypoh_bot2", "kaypoh_bot")
    assert not mentions("hi kaypoh_bot", "kaypoh_bot")


def test_mentioned_bots_all_answer():
    got = pick_responders("@auntie_bot @ahlian_bot what to eat", None, BOTS, 0.0, FixedRng(0.0))
    assert names(got) == ["Auntie", "Ah Lian"]


def test_reply_to_bot_message_answers():
    got = pick_responders("really?", 3, BOTS, 0.0, FixedRng(0.0))
    assert names(got) == ["Ah Lian"]


def test_addressed_bot_means_no_random_jump_in():
    got = pick_responders("@kaypoh_bot hi", None, BOTS, 1.0, FixedRng(0.0))
    assert names(got) == ["Kaypoh"]


def test_jump_in_chance():
    assert pick_responders("hello", None, BOTS, 0.1, FixedRng(0.05)) == [BOTS[0]]
    assert pick_responders("hello", None, BOTS, 0.1, FixedRng(0.5)) == []
    assert pick_responders("hello", None, BOTS, 0.0, random.Random(1)) == []


def test_jump_in_is_one_character_at_about_ten_percent():
    rng = random.Random(42)
    runs = 20000
    sizes = [len(pick_responders("hello", None, BOTS, 0.10, rng)) for _ in range(runs)]
    assert max(sizes) == 1
    assert 0.08 < sum(sizes) / runs < 0.12


def test_plain_name_is_case_insensitive_whole_word():
    assert is_named("hey AUNTIE what to eat", A)
    assert is_named("auntie, ah", A)
    assert is_named("Aunty!", A)
    assert is_named("kaypoh", K)
    assert not is_named("auntieee", A)
    assert not is_named("unkaypoh", K)
    assert not is_named("pre-auntie2", A)


def test_multi_word_alias_allows_any_spacing_and_case():
    assert is_named("oi ah lian", L)
    assert is_named("oi AH   LIAN come", L)
    assert is_named("ahlian where", L)
    assert not is_named("ah lianxi", L)
    assert not is_named("lian", L)  # only listed aliases count


def test_username_still_works_without_aliases():
    nameless = SimpleNamespace(name="X", username="x_bot", bot_id=9, aliases=())
    assert is_named("@x_bot hi", nameless)
    assert not is_named("x hi", nameless)


def test_plain_name_triggers_reply_and_several_names_all_answer():
    assert names(pick_responders("Auntie, what to eat?", None, BOTS, 0.0, FixedRng(0.0))) == ["Auntie"]
    assert names(pick_responders("kaypoh and ah lian come", None, BOTS, 0.0, FixedRng(0.0))) == ["Kaypoh", "Ah Lian"]


def test_plain_name_in_bot_reply_chains_but_respects_cap():
    assert names(chain_targets("Auntie say wrong lah, ask ah lian", K, BOTS, 5)) == ["Auntie", "Ah Lian"]
    assert names(chain_targets("kaypoh sia", K, BOTS, 5)) == []  # a bot naming itself does not chain
    spoke = []

    def respond(bot):
        spoke.append(bot.name)
        return {"Kaypoh": "auntie leh", "Auntie": "ah lian eh", "Ah Lian": "kaypoh hello"}[bot.name]

    run_chain([K], BOTS, respond, max_chain=2)
    assert spoke == ["Kaypoh", "Auntie", "Ah Lian"]


# --- chain cap ---


def test_chain_targets_skips_self_and_respects_slots():
    text = "@kaypoh_bot @auntie_bot @ahlian_bot"
    assert names(chain_targets(text, K, BOTS, 5)) == ["Auntie", "Ah Lian"]
    assert names(chain_targets(text, K, BOTS, 1)) == ["Auntie"]
    assert chain_targets(text, K, BOTS, 0) == []


def test_chain_stops_at_cap():
    # Everyone always tags the next one: K -> A -> L -> K -> ... forever without a cap.
    nxt = {"Kaypoh": "@auntie_bot", "Auntie": "@ahlian_bot", "Ah Lian": "@kaypoh_bot"}
    spoke = []

    def respond(bot):
        spoke.append(bot.name)
        return f"hmm {nxt[bot.name]}"

    run_chain([K], BOTS, respond, max_chain=2)
    assert spoke == ["Kaypoh", "Auntie", "Ah Lian"]  # 1 direct + 2 chained


def test_chain_zero_cap_means_only_direct_replies():
    spoke = []

    def respond(bot):
        spoke.append(bot.name)
        return "@auntie_bot"

    run_chain([K], BOTS, respond, max_chain=0)
    assert spoke == ["Kaypoh"]


def test_chain_does_not_double_queue_pending_bot():
    spoke = []

    def respond(bot):
        spoke.append(bot.name)
        return "@auntie_bot" if bot is K else "ok"

    # Auntie is already a direct responder, so Kaypoh tagging her adds nothing.
    run_chain([K, A], BOTS, respond, max_chain=2)
    assert spoke == ["Kaypoh", "Auntie"]


def test_chain_skips_failed_reply():
    spoke = []

    def respond(bot):
        spoke.append(bot.name)
        return None

    run_chain([K, A], BOTS, respond, max_chain=2)
    assert spoke == ["Kaypoh", "Auntie"]


# --- budget and rate limit ---


class Clock:
    def __init__(self, start):
        self.t = start

    def __call__(self):
        return self.t


def test_daily_cap_announces_once_then_silent_then_resets_at_midnight():
    clock = Clock(datetime(2026, 1, 1, 23, 0))
    b = Budget(daily_cap=2, per_user_per_min=10, now=clock)
    assert [b.take_call(-1) for _ in range(5)] == ["ok", "ok", "announce", "closed", "closed"]
    clock.t = datetime(2026, 1, 2, 0, 1)
    assert b.take_call(-1) == "ok"


def test_daily_cap_is_counted_per_group():
    clock = Clock(datetime(2026, 1, 1, 23, 0))
    b = Budget(daily_cap=2, per_user_per_min=10, now=clock)
    assert [b.take_call(-1) for _ in range(3)] == ["ok", "ok", "announce"]
    assert b.remaining(-1) == 0 and b.remaining(-2) == 2
    assert [b.take_call(-2) for _ in range(3)] == ["ok", "ok", "announce"]  # group 2 gets its own closed line
    clock.t = datetime(2026, 1, 2, 0, 1)
    assert b.take_call(-1) == "ok" and b.take_call(-2) == "ok"  # both reset at midnight


def test_user_rate_limit_per_minute():
    clock = Clock(datetime(2026, 1, 1, 12, 0, 0))
    b = Budget(daily_cap=100, per_user_per_min=3, now=clock)
    assert [b.allow_user(7) for _ in range(4)] == [True, True, True, False]
    assert b.allow_user(8)  # other users are not affected
    clock.t += timedelta(seconds=61)
    assert b.allow_user(7)


# --- history ---


def test_history_keeps_last_n_per_chat():
    h = History(size=3)
    for i in range(5):
        h.add(-1, "Sam", f"m{i}")
    h.add(-2, "Lee", "other chat")
    assert h.render(-1) == "Sam: m2\nSam: m3\nSam: m4"
    assert h.render(-2) == "Lee: other chat"
    assert h.render(-3) == ""


def test_history_truncates_long_lines():
    h = History(size=3, max_line=5)
    h.add(-1, "Sam", "abcdefghij")
    assert h.render(-1) == "Sam: abcde"


# --- reply cleanup ---


def test_clean_reply_strips_name_prefix_and_caps_length():
    assert clean_reply("Auntie: eat already?", "Auntie") == "eat already?"
    assert clean_reply("  hello  ", "Auntie") == "hello"
    assert len(clean_reply("x" * 5000, "Auntie")) == 1000


# --- provider choice ---


def test_provider_defaults_to_deepseek():
    assert pick_provider({"default_model": "deepseek-flash"}) == ("deepseek", "DEEPSEEK_API_KEY", "deepseek-flash")


def test_provider_claude_uses_anthropic_key_and_haiku_default():
    settings = {"provider": "claude", "default_model": "deepseek-flash"}
    assert pick_provider(settings) == ("claude", "ANTHROPIC_API_KEY", "claude-haiku-5-5")


def test_provider_claude_model_can_be_overridden():
    settings = {"provider": "claude", "default_model": "deepseek-flash", "claude_model": "claude-sonnet-5-5"}
    assert pick_provider(settings)[2] == "claude-sonnet-5-5"


def test_unknown_provider_is_rejected():
    with pytest.raises(ValueError):
        pick_provider({"provider": "openai", "default_model": "x"})


def test_reply_reason():
    assert reply_reason("hi @kaypoh_bot", None, K) == "mention"
    assert reply_reason("hi Auntie", None, A) == "name"
    assert reply_reason("hello", 3, L) == "reply-to"
    assert reply_reason("hello", None, K) == "jump-in"


# --- one human message seen by every bot's poller ---


def make_relay(monkeypatch, replies, **extra):
    """Relay with fake replies. `replies[bot.name]` is the text that bot sends."""
    from kopitiam import Relay

    settings = dict(
        allowed_chat_ids=[-1], jump_in_chance=0.0, max_chain=2, max_tokens=10,
        history_size=30, daily_call_cap=100, user_msgs_per_min=100, reactions=False,
    )
    settings.update(extra)
    state_path = Path(tempfile.mkdtemp()) / "state.json"  # never touch the real state.json
    relay = Relay({"settings": settings}, BOTS, "deepseek", "key", state_path)
    sent = []

    def fake_reply(bot, chat_id):
        sent.append(bot.name)
        return replies[bot.name]

    monkeypatch.setattr(relay, "reply", fake_reply)
    return relay, sent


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
    assert sent == ["Kaypoh", "Auntie", "Ah Lian"]


def test_format_now_with_fixed_clock():
    from zoneinfo import ZoneInfo

    fixed = datetime(2026, 11, 28, 22, 22, tzinfo=ZoneInfo("Asia/Singapore"))
    assert format_now(fixed, "Asia/Singapore") == "Sat 28 Nov 2026, 10.22pm (Singapore)"
    assert format_now(fixed.replace(hour=0, minute=5), "America/New_York") == "Sat 28 Nov 2026, 12.05am (New York)"


def reply_update(quoted):
    update = update_for_poller(11)
    update["message"]["text"] = "lol true"
    update["message"]["reply_to_message"] = quoted
    return update


def test_reply_to_bot_puts_quote_in_history(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    relay.handle_update(reply_update({"text": "aiyo so expensive", "from": {"id": 2, "is_bot": True}}))
    assert relay.history.render(-1) == 'Ali (replying to Auntie: "aiyo so expensive"): lol true'


def test_reply_to_human_uses_first_name(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    relay.handle_update(reply_update({"text": "hello", "from": {"id": 9, "first_name": "Bob"}}))
    assert relay.history.render(-1) == 'Ali (replying to Bob: "hello"): lol true'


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
    assert relay.history.render(-1) == 'Ali (replying to Auntie: "see you at 2am"): lol true'


def test_late_copy_does_not_double_reply_when_first_copy_had_it(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    with_reply = reply_update({"text": "x", "from": {"id": 2, "is_bot": True}})
    plain = reply_update({})
    del plain["message"]["reply_to_message"]
    relay.handle_update(with_reply)
    relay.handle_update(plain)
    assert sent == ["Auntie"]


# --- members and saved state ---


def test_members_line():
    assert members_line({}) == ""
    assert members_line({"1": "Ali", "2": "Mei"}) == "People in this group: Ali, Mei\n"


def test_rename_updates_member_and_prompt_lists_members(monkeypatch):
    relay, _ = make_relay(monkeypatch, {b.name: "ok" for b in BOTS})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append((system, prompt)) or "hi"
    relay.members[-1] = {"7": "Ali"}
    relay.members[-1]["7"] = "Jacob"  # same user id, new name
    relay.members[-1]["8"] = "Mei"
    bot = SimpleNamespace(id="auntie", name="Auntie", model="m", persona="persona")
    relay.generate(bot, -1)
    system, prompt = seen[0]
    assert "People in this group: Jacob, Mei\nCurrent time" in prompt
    assert "Jacob" not in system and "Ali" not in prompt


def test_state_round_trip(tmp_path):
    path = tmp_path / "state.json"
    h, members = History(size=2), {-1: {"7": "Ali"}}
    for i in range(3):
        h.add(-1, "Ali", f"line {i}")
    save_state(path, h, members)
    h2, members2 = History(size=2), {}
    load_state(path, h2, members2)
    assert h2.render(-1) == "Ali: line 1\nAli: line 2"
    assert members2 == members
    assert not (tmp_path / "state.json.tmp").exists()


def test_missing_or_broken_state_starts_empty(tmp_path):
    for content in (None, "{not json", '{"history": 5, "members": {}}', '{"history": {}}'):
        path = tmp_path / "state.json"
        path.unlink(missing_ok=True)
        if content is not None:
            path.write_text(content)
        h, members = History(), {}
        load_state(path, h, members)
        assert h.chats == {} and members == {}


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


# --- daily events ---


def test_pick_event_is_stable_per_day_and_name():
    from datetime import date

    events = [f"event {i}" for i in range(20)]
    day = date(2026, 11, 28)
    assert pick_event(events, day, "Auntie") == pick_event(events, day, "Auntie")
    assert pick_event(events, day, "Auntie") in events
    picks = {pick_event(events, date(2026, 11, d), "Auntie") for d in range(1, 29)}
    assert len(picks) > 1  # changes between days
    assert pick_event([], day, "Auntie") == ""


def test_event_line_goes_in_the_request_not_the_system_prompt(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append((system, prompt)) or "hi"
    bot = SimpleNamespace(id="auntie", name="Auntie", model="m", persona="persona", events=("kaya ran out",))
    relay.generate(bot, -1)
    system, prompt = seen[0]
    assert "today for you: kaya ran out\nCurrent time" in prompt
    assert "kaya" not in system
    relay.events_on = False
    relay.generate(bot, -1)
    assert "today for you" not in seen[1][1]


def test_event_files_have_about_twenty_lines():
    for name in ("kaypoh", "auntie", "ahlian"):
        lines = [l for l in (Path(__file__).parent / "events" / f"{name}.txt").read_text().splitlines() if l.strip()]
        assert 15 <= len(lines) <= 25


# --- polls ---


def test_parse_poll_strips_marker_and_returns_poll():
    text, poll = parse_poll("Eh which one ah?\n[poll: Kopi or teh? | Kopi | Teh]")
    assert text == "Eh which one ah?"
    assert poll == ("Kopi or teh?", ["Kopi", "Teh"])


def test_parse_poll_bad_markers_are_only_stripped():
    for bad in ("[poll: Only question?]", "[poll: Q? | A]", "[poll: Q? | A | B | C | D | E]", "[poll: | A | B]", "[poll: Q? | A | | B]"):
        assert parse_poll(f"hi {bad}") == ("hi", None)
    assert parse_poll("no marker here") == ("no marker here", None)


def test_daily_counter_resets_next_day():
    day = [datetime(2026, 11, 28, 10)]
    c = DailyCounter(lambda: day[0])
    c.add("g")
    c.add("g")
    assert c.get("g") == 2 and c.get("other") == 0
    day[0] += timedelta(days=1)
    assert c.get("g") == 0


def poll_relay(monkeypatch, text, **extra):
    relay, _ = make_relay(monkeypatch, {}, **extra)
    relay.reply = type(relay).reply.__get__(relay)  # make_relay fakes reply; these tests need the real one
    calls = []
    relay.api = {b.id: SimpleNamespace(call=lambda method, _b=b, **p: calls.append((_b.name, method, p))) for b in BOTS}
    relay.generate = lambda bot, chat_id, instruction=None: text
    return relay, calls


def test_kaypoh_poll_is_posted_after_text_and_limited_per_day(monkeypatch):
    K.polls = True
    relay, calls = poll_relay(monkeypatch, "Wah who win ah?\n[poll: Who win? | Auntie | Ah Lian]", polls_per_day=2)
    for _ in range(3):
        assert relay.reply(K, -1) == "Wah who win ah?"
    methods = [m for _, m, _ in calls]
    assert methods == ["sendMessage", "sendPoll", "sendMessage", "sendPoll", "sendMessage"]  # third poll refused
    poll = calls[1][2]
    assert poll["question"] == "Who win?" and poll["options"] == [{"text": "Auntie"}, {"text": "Ah Lian"}] and poll["is_anonymous"] is False
    assert "[poll" not in relay.history.render(-1)


def test_poll_from_other_character_or_switched_off_is_only_stripped(monkeypatch):
    A.polls = False
    relay, calls = poll_relay(monkeypatch, "hmm [poll: Q? | A | B]")
    relay.reply(A, -1)
    assert [m for _, m, _ in calls] == ["sendMessage"]
    assert calls[0][2]["text"] == "hmm"
    K.polls = True
    relay, calls = poll_relay(monkeypatch, "hmm [poll: Q? | A | B]", polls=False)
    relay.reply(K, -1)
    assert [m for _, m, _ in calls] == ["sendMessage"]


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
    relay.generate(SimpleNamespace(id="auntie", name="Auntie", model="m", persona="p"), -1, "The chat has been quiet; start a conversation.")
    assert "next message. The chat has been quiet; start a conversation. Reply with" in seen[0]


# --- long-term memory ---


def test_parse_notes_cleans_bullets_and_caps_lines():
    raw = "- Ali likes kopi\n* Mei has a dog\n3. Bob hates Mondays\n\n" + "\n".join(f"line {i}" for i in range(20))
    got = parse_notes(raw)
    assert got[:3] == ["Ali likes kopi", "Mei has a dog", "Bob hates Mondays"]
    assert len(got) == 10
    assert len(parse_notes("x" * 500)[0]) == 200
    assert parse_notes("  \n ") == []


def test_notes_line():
    assert notes_line([]) == ""
    assert notes_line(["a", "b"]) == "Your notes about people:\n- a\n- b\n"


def test_notes_and_counts_round_trip(tmp_path):
    path = tmp_path / "state.json"
    notes, counts = {-1: {"auntie": ["Ali likes kopi"]}}, {-1: 49}
    save_state(path, History(), {}, notes, counts)
    notes2, counts2 = {}, {}
    load_state(path, History(), {}, notes2, counts2)
    assert notes2 == notes and counts2 == counts
    path.write_text('{"history": {}, "members": {}}')  # state from before notes existed
    notes3, counts3 = {}, {}
    load_state(path, History(), {}, notes3, counts3)
    assert notes3 == {} and counts3 == {}


def human_update(i):
    return {"message": {"message_id": i, "date": i, "text": f"msg {i}", "chat": {"id": -1, "type": "group"},
                        "from": {"id": 7, "is_bot": False, "first_name": "Ali"}}}


def test_notes_update_every_n_human_messages_and_reach_the_request(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, memory=True, memory_every=3)
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "- Ali likes kopi\n- Ali has a cat"
    for i in range(1, 3):
        relay.handle_update(human_update(i))
    assert prompts == []
    relay.handle_update(human_update(3))
    assert len(prompts) == 3  # one call per character
    assert relay.budget.calls[-1] == 3  # counted in the daily cap
    assert "sensitive" in prompts[0] and "health" in prompts[0]
    assert relay.notes[-1]["auntie"] == ["Ali likes kopi", "Ali has a cat"]
    prompts.clear()
    relay.generate(A, -1)
    assert "Your notes about people:\n- Ali likes kopi\n- Ali has a cat\nCurrent time" in prompts[0]
    assert relay.counts[-1] == 3


def test_buffer_fills_with_human_and_bot_lines_and_feeds_notes(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, memory=True, memory_every=40)
    relay.history.add(-1, "Ali", "old line")
    relay.history.add(-1, "Auntie", "bot line")
    assert relay.history.render_buffer(-1) == "Ali: old line\nAuntie: bot line"
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "- x"
    for i in range(35):  # more than history_size: the buffer still has every line
        relay.history.add(-1, "Ali", f"line {i}")
    relay.update_notes(-1)
    assert "Ali: old line\nAuntie: bot line\nAli: line 0" in prompts[0] and "Ali: line 34" in prompts[0]
    assert relay.history.render_buffer(-1) == ""  # cleared after all characters updated


def test_buffer_cap_drops_oldest():
    h = History(size=30, buffer_max=3)
    for i in range(5):
        h.add(-1, "Ali", f"line {i}")
    assert h.render_buffer(-1) == "Ali: line 2\nAli: line 3\nAli: line 4"


def test_buffer_kept_when_every_call_fails(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})

    def boom(*a):
        raise RuntimeError("down")

    relay.complete = boom
    relay.history.add(-1, "Ali", "hello")
    relay.update_notes(-1)
    assert relay.history.render_buffer(-1) == "Ali: hello"


def test_buffer_kept_when_cap_skips_a_character(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    relay.complete = lambda *a: "- x"
    relay.budget.calls[-1] = relay.budget.daily_cap - 1  # one call left, two characters skipped
    relay.history.add(-1, "Ali", "hello")
    relay.update_notes(-1)
    assert relay.history.render_buffer(-1) == "Ali: hello"


def test_buffer_state_round_trip_and_old_state_file(tmp_path):
    path = tmp_path / "state.json"
    h = History(size=2, buffer_max=5)
    for i in range(4):
        h.add(-1, "Ali", f"line {i}")
    save_state(path, h, {})
    h2 = History(size=2, buffer_max=5)
    load_state(path, h2, {})
    assert h2.render_buffer(-1) == h.render_buffer(-1) == "Ali: line 0\nAli: line 1\nAli: line 2\nAli: line 3"
    path.write_text('{"history": {}, "members": {}}')  # state from before the buffer existed
    h3 = History()
    load_state(path, h3, {})
    assert h3.buffers == {}


def test_notes_update_skipped_when_off_or_cap_short(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, memory=False, memory_every=1)
    relay.complete = lambda *a: "- x"
    relay.handle_update(human_update(1))
    assert relay.notes == {}
    relay.memory_on = True
    relay.budget.calls[-1] = relay.budget.daily_cap - 1  # only one call left
    relay.handle_update(human_update(2))
    assert list(relay.notes[-1]) == ["kaypoh"] and relay.budget.remaining(-1) == 0


# --- group debates ---

USERNAMES = ["kaypoh_bot", "auntie_bot", "ahlian_bot"]


def test_parse_debate():
    assert parse_debate("/debate kopi vs teh", USERNAMES) == "kopi vs teh"
    assert parse_debate("/debate@Auntie_Bot  pineapple on pizza\n ok", USERNAMES) == "pineapple on pizza ok"
    assert parse_debate("/debate@other_bot kopi", USERNAMES) is None
    assert parse_debate("/debate", USERNAMES) == ""
    assert parse_debate("/debate@auntie_bot", USERNAMES) == ""
    assert parse_debate("/debate@other_bot", USERNAMES) is None
    assert parse_debate("let's /debate kopi", USERNAMES) is None
    assert parse_debate("/debatexyz kopi", USERNAMES) is None


def debate_relay(monkeypatch, **extra):
    relay, _ = make_relay(monkeypatch, {}, **extra)
    relay.reply = type(relay).reply.__get__(relay)
    calls = []
    relay.api = {b.id: SimpleNamespace(call=lambda method, _b=b, **p: calls.append((_b.name, method, p))) for b in BOTS}
    return relay, calls


def debate_update(i, text):
    u = human_update(i)
    u["message"]["text"] = text
    return u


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


def test_group_at_cap_gets_closed_line_other_group_still_replies(monkeypatch):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=1)
    relay.generate = lambda bot, chat_id, instruction=None: "hi"
    K.closed_line = "closed lah"
    relay.reply(K, -1)
    relay.reply(K, -1)  # group -1 is at its cap: closed line
    relay.reply(K, -1)  # then silent
    relay.reply(K, -2)  # other group still works
    texts = [(p["chat_id"], p["text"]) for _, _, p in calls]
    assert texts == [(-1, "hi"), (-1, "closed lah"), (-2, "hi")]


# --- news ---

SAMPLE_RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>Sample</title>
<item><title>Old bus news</title><description>Buses &lt;b&gt;late&lt;/b&gt;</description><pubDate>Sat, 28 Nov 2026 08:00:00 +0800</pubDate></item>
<item><title>MRT line &amp; fares</title><description>&lt;p&gt;Fares &lt;a href="x"&gt;go up&lt;/a&gt; soon.&lt;/p&gt;</description><pubDate>Sat, 28 Nov 2026 22:00:00 +0800</pubDate></item>
<item><title>Hawker centre reopens</title><description>Hawker centre reopens</description><pubDate>Sat, 28 Nov 2026 20:00:00 +0800</pubDate></item>
<item><description>No title here</description></item>
</channel></rss>"""

NEWS_FEEDS = [{"name": "Sample", "url": "http://feed.invalid/rss"}]


def test_parse_news():
    assert parse_news("/news", USERNAMES) == ""
    assert parse_news("/news MRT", USERNAMES) == "MRT"
    assert parse_news("/news@Kaypoh_Bot  hawker\n centre", USERNAMES) == "hawker centre"
    assert parse_news("/news@other_bot", USERNAMES) is None
    assert parse_news("/newsletter", USERNAMES) is None
    assert parse_news("any /news?", USERNAMES) is None


def test_parse_feed_strips_html_and_skips_items_without_title():
    items = parse_feed(SAMPLE_RSS, "Sample")
    assert [i["title"] for i in items] == ["Old bus news", "MRT line & fares", "Hawker centre reopens"]
    assert items[0]["description"] == "Buses late"
    assert items[1]["description"] == "Fares go up soon."
    assert items[2]["description"] == ""  # same as the title
    assert items[0]["date"].year == 2026


def test_parse_feed_caps_length_and_rejects_bad_xml():
    long_rss = "<rss><channel><item><title>" + "a" * 500 + "</title></item></channel></rss>"
    assert len(parse_feed(long_rss, "S")[0]["title"]) == 150
    with pytest.raises(Exception):
        parse_feed("<html>not rss", "S")


def test_pick_headlines_topic_filter():
    items = parse_feed(SAMPLE_RSS, "Sample")
    assert len(pick_headlines(items, "", count=2)) == 2
    assert [i["title"] for i in pick_headlines(items, "mrt")] == ["MRT line & fares"]
    assert pick_headlines(items, "football") == []


def news_relay(monkeypatch, body=SAMPLE_RSS, **extra):
    relay, calls = debate_relay(monkeypatch, **{"news_feeds": NEWS_FEEDS, **extra})
    fetched = []

    def fake_get(url):
        fetched.append(url)
        if isinstance(body, Exception):
            raise body
        return SimpleNamespace(text=body, raise_for_status=lambda: None)

    relay.http = SimpleNamespace(get=fake_get)
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "wah so shiok"
    return relay, calls, prompts, fetched


def test_news_gives_kaypoh_newest_headlines_and_costs_one_call(monkeypatch):
    relay, calls, prompts, fetched = news_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/news"), K)
    assert fetched == ["http://feed.invalid/rss"]
    assert [(n, m, p["text"]) for n, m, p in calls] == [("Kaypoh", "sendMessage", "wah so shiok")]
    assert relay.budget.calls[-1] == 1
    prompt = prompts[0]
    assert "Headlines (from Sample, fetched " in prompt and "Do not invent facts" in prompt
    assert prompt.index("MRT line & fares") < prompt.index("Hawker centre reopens") < prompt.index("Old bus news")
    assert "Fares go up soon." in prompt and "<p>" not in prompt


def test_news_is_cached_for_30_minutes(monkeypatch):
    relay, calls, prompts, fetched = news_relay(monkeypatch)
    clock = [datetime(2026, 11, 29, 10, 0)]
    relay.clock = lambda tz=None: clock[0]
    relay.handle_update(debate_update(1, "/news"), K)
    clock[0] += timedelta(minutes=29)
    relay.handle_update(debate_update(2, "/news@kaypoh_bot"), K)
    assert len(fetched) == 1 and len(prompts) == 2
    clock[0] += timedelta(minutes=2)
    relay.handle_update(debate_update(3, "/news"), K)
    assert len(fetched) == 2


def test_news_topic_without_match_makes_kaypoh_say_so(monkeypatch):
    relay, calls, prompts, _ = news_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/news football"), K)
    assert "found no headline with it" in prompts[0] and "Hawker" not in prompts[0]
    assert relay.budget.calls[-1] == 1


def test_news_feed_down_gets_one_fixed_line_and_a_warning(monkeypatch, caplog):
    relay, calls, prompts, fetched = news_relay(monkeypatch, body=OSError("down"))
    relay.handle_update(debate_update(1, "/news"), K)
    assert [(n, p["text"]) for n, _, p in calls] == [("Kaypoh", NEWS_DOWN_LINE)]
    assert prompts == [] and relay.budget.calls.get(-1, 0) == 0
    assert "News feed Sample error" in caplog.text
    relay.handle_update(debate_update(2, "/news"), K)  # failure is not cached
    assert len(fetched) == 2


def test_news_bad_xml_is_handled_like_a_down_feed(monkeypatch):
    relay, calls, prompts, _ = news_relay(monkeypatch, body="<html>oops")
    relay.handle_update(debate_update(1, "/news"), K)
    assert [p["text"] for _, _, p in calls] == [NEWS_DOWN_LINE]


def test_news_without_feeds_in_config_is_a_normal_message(monkeypatch):
    relay, calls, prompts, fetched = news_relay(monkeypatch, news_feeds=[])
    relay.handle_update(debate_update(1, "/news"), K)
    assert fetched == []


# --- ask ---

OWNER = 7


def ask_relay(monkeypatch, output="Paris is the capital (Source: Wikipedia)", **extra):
    relay, calls = debate_relay(monkeypatch, **{"ask_allowed_user_ids": [OWNER], **extra})
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "retold"
    runs = []

    def fake_run(command, timeout, shared_dir=False):
        runs.append((command, timeout, shared_dir))
        if isinstance(output, Exception):
            raise output
        return output

    relay.run_claude = fake_run
    threads = []
    monkeypatch.setattr("kopitiam.threading.Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: threads.append((target, args))))
    return relay, calls, prompts, runs, threads


def texts(calls):
    return [(n, p["text"]) for n, m, p in calls if m == "sendMessage"]


def test_parse_ask():
    assert parse_ask("/ask who is PM", BOTS) == (None, "who is PM")
    assert parse_ask("/ask", BOTS) == (None, "")
    assert parse_ask("/ask auntie weather today", BOTS) == (A, "weather today")
    assert parse_ask("/ask Ah Lian weather", BOTS) == (L, "weather")
    assert parse_ask("/ask@jal_bot who", BOTS) is None
    assert parse_ask("/ask@auntie_bot who is PM", BOTS) == (A, "who is PM")
    assert parse_ask("/ask@auntie_bot kaypoh who", BOTS) == (K, "who")  # first word wins
    assert parse_ask("/ask auntieman is who", BOTS) == (None, "auntieman is who")
    assert parse_ask("/asking", BOTS) is None and parse_ask("hi /ask x", BOTS) is None


def test_ask_command_is_search_and_fetch_only_and_has_no_shell():
    cmd = ask_command("/bin/claude", "q?", datetime(2026, 11, 29).date(), "claude-sonnet-5-5")
    assert cmd[:3] == ["/bin/claude", "-p", "q?"]
    for flag in ("--tools", "--allowedTools"):
        assert sorted(cmd[cmd.index(flag) + 1].split(",")) == ["WebFetch", "WebSearch"]
    assert cmd[cmd.index("--setting-sources") + 1] == "" and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk" and cmd[cmd.index("--model") + 1] == "claude-sonnet-5-5"
    assert "2026" in cmd[cmd.index("--append-system-prompt") + 1]
    joined = " ".join(cmd)
    assert "Bash" not in joined
    assert ask_command("/bin/claude", "q", datetime(2026, 11, 29).date(), "m", "kopitiam-ask")[:5] == ["sudo", "-n", "-u", "kopitiam-ask", "-H"]


def test_ask_env_has_no_secrets(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN_KAYPOH", "x")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    assert set(ask_env()) <= {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR"}


def test_ask_owner_gets_wait_line_then_character_retells_facts(monkeypatch):
    relay, calls, prompts, runs, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask auntie capital of France"), K)
    assert texts(calls) == [("Auntie", ASK_WAIT_LINE)] and relay.asking
    (target, args), = threads
    target(*args)
    assert texts(calls)[-1] == ("Auntie", "retold") and not relay.asking
    command, timeout, shared = runs[0]
    assert command[2] == "capital of France" and timeout == 90 and shared is False
    assert "Facts you just looked up (from web search):\nParis is the capital" in prompts[0]
    assert relay.budget.calls[-1] == 1 and relay.ask_counts.get("all") == 1


def test_ask_default_character_is_kaypoh_and_bot_tag_picks(monkeypatch):
    relay, calls, *_ = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask who"), A)
    relay.asking = False
    relay.handle_update(debate_update(2, "/ask@ahlian_bot who"), A)
    assert [n for n, _ in texts(calls)] == ["Kaypoh", "Ah Lian"]


def test_ask_other_user_is_refused_without_cli_or_llm(monkeypatch):
    relay, calls, prompts, runs, threads = ask_relay(monkeypatch)
    u = debate_update(1, "/ask who")
    u["message"]["from"]["id"] = 99
    relay.handle_update(u, K)
    assert texts(calls) == [("Kaypoh", ASK_NOT_ALLOWED_LINE)] and not threads and not runs and not prompts
    assert relay.ask_counts.get("all") == 0


def test_bare_ask_gets_hint(monkeypatch):
    relay, calls, _, _, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask"), K)
    relay.handle_update(debate_update(2, "/ask auntie"), K)
    assert [t for _, t in texts(calls)] == [ASK_HINT, ASK_HINT] and not threads


def test_ask_busy_and_daily_cap(monkeypatch):
    relay, calls, _, _, threads = ask_relay(monkeypatch, ask_per_day=2)
    relay.handle_update(debate_update(1, "/ask one"), K)
    relay.handle_update(debate_update(2, "/ask two"), K)  # first still running
    assert texts(calls)[-1][1] == ASK_BUSY_LINE and relay.ask_counts.get("all") == 1
    threads[0][0](*threads[0][1])
    relay.handle_update(debate_update(3, "/ask two"), K)
    threads[1][0](*threads[1][1])
    relay.handle_update(debate_update(4, "/ask three"), K)
    assert texts(calls)[-1][1] == ASK_CAP_LINE and len(threads) == 2
    relay.clock = lambda tz=None: datetime(2099, 1, 1, 9, 0)  # next local day
    relay.handle_update(debate_update(5, "/ask three"), K)
    assert len(threads) == 3


def test_ask_cli_failure_gives_fixed_line_and_a_warning(monkeypatch, caplog):
    relay, calls, prompts, _, threads = ask_relay(monkeypatch, output=RuntimeError("boom"))
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert texts(calls)[-1] == ("Kaypoh", ASK_FAILED_LINE) and not prompts and not relay.asking
    assert "Ask error: RuntimeError" in caplog.text and "who" not in caplog.text.replace("whole", "")
    relay.handle_update(debate_update(2, "/ask who"), K)  # next one works
    assert len(threads) == 2


def test_ask_empty_answer_gives_fixed_line(monkeypatch):
    relay, calls, prompts, _, threads = ask_relay(monkeypatch, output="")
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert texts(calls)[-1][1] == ASK_FAILED_LINE and not prompts


def test_ask_run_as_is_passed_on(monkeypatch):
    relay, _, _, runs, threads = ask_relay(monkeypatch, ask_run_as="kopitiam-ask")
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    command, _, shared = runs[0]
    assert command[:5] == ["sudo", "-n", "-u", "kopitiam-ask", "-H"] and shared is True


def test_ask_uses_claude_path_from_config_else_which(monkeypatch):
    monkeypatch.setattr("kopitiam.shutil.which", lambda name: "/found/claude")
    relay, _, _, runs, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert runs[0][0][0] == "/found/claude"
    relay, _, _, runs, threads = ask_relay(monkeypatch, ask_claude_path="/Users/kopitiam-ask/.local/bin/claude", ask_run_as="kopitiam-ask")
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert runs[0][0][:6] == ["sudo", "-n", "-u", "kopitiam-ask", "-H", "/Users/kopitiam-ask/.local/bin/claude"]


def test_ask_wait_line_comes_from_own_character_list(monkeypatch):
    import tomllib
    from kopitiam import HERE
    lines = {c["name"]: c["ask_wait_lines"] for c in tomllib.loads((HERE / "config.toml").read_text(encoding="utf-8"))["characters"]}
    assert set(lines) == {"Kaypoh", "Auntie", "Ah Lian"} and all(len(v) == 5 for v in lines.values())
    for bot, name in ((K, "Kaypoh"), (A, "Auntie"), (L, "Ah Lian")):
        monkeypatch.setattr(bot, "ask_wait_lines", tuple(lines[name]), raising=False)
        relay, calls, prompts, runs, threads = ask_relay(monkeypatch)
        relay.handle_update(debate_update(1, f"/ask {name.lower().replace(' ', '')} capital of France"), K)
        assert texts(calls)[0][1] in lines[name]


def test_merge_config_tables_merge_lists_and_scalars_replace():
    from kopitiam import merge_config
    base = {"settings": {"a": 1, "b": [1, 2], "c": "x"}, "other": 5}
    out = merge_config(base, {"settings": {"b": [9], "c": "y"}})
    assert out == {"settings": {"a": 1, "b": [9], "c": "y"}, "other": 5}
    assert base["settings"]["b"] == [1, 2]  # inputs not changed


def test_merge_config_character_overrides_one_field_by_id():
    from kopitiam import merge_config
    base = {"characters": [{"id": "a", "name": "A", "x": 1}, {"id": "b", "name": "B"}]}
    out = merge_config(base, {"characters": [{"id": "b", "name": "Bee"}]})
    assert out["characters"] == [{"id": "a", "name": "A", "x": 1}, {"id": "b", "name": "Bee"}]


def test_load_config_missing_local_file_gives_defaults(tmp_path):
    from kopitiam import load_config
    (tmp_path / "config.toml").write_text('[settings]\nreactions = true\n', encoding="utf-8")
    assert load_config(tmp_path / "config.toml", tmp_path / "config.local.toml") == {"settings": {"reactions": True}}


def test_load_config_local_overrides_nested_value(tmp_path, caplog):
    from kopitiam import load_config
    (tmp_path / "config.toml").write_text('[settings]\nreactions = true\nids = [1]\nkeep = 3\n', encoding="utf-8")
    (tmp_path / "config.local.toml").write_text('[settings]\nreactions = false\nids = [7, 8]\n', encoding="utf-8")
    with caplog.at_level("INFO"):
        config = load_config(tmp_path / "config.toml", tmp_path / "config.local.toml")
    assert config == {"settings": {"reactions": False, "ids": [7, 8], "keep": 3}}
    assert "config.toml, config.local.toml" in caplog.text and "7" not in caplog.text

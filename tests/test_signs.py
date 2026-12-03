"""Tests for kopitiam: signs (reactions, closed and rate-limit lines). No network."""

import random
import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.routing import is_tiny, pick_reaction
from helpers import K, A, L, BOTS, FixedRng, make_relay, debate_relay, debate_update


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


def test_closed_name_plus_all_gives_the_sign_from_the_named_character(monkeypatch):
    relay, calls = closed_relay(monkeypatch, group_aliases=["all", "yall"])
    say(relay, 1, "Ah Lian and all, hello")
    assert [(n, p["text"]) for n, m, p in calls if m == "sendMessage"] == [("Ah Lian", "ahlian closed")]


def test_cap_runs_out_inside_one_message_the_second_named_character_gives_a_sign(monkeypatch):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=1)
    relay.complete = lambda model, system, prompt: "hi there"
    say(relay, 1, "Kaypoh and Ah Lian, hello")
    assert [(n, p["text"]) for n, m, p in calls if m == "sendMessage"] == [("Kaypoh", "hi there"), ("Ah Lian", "ahlian closed")]


@pytest.mark.parametrize("cap", [0, 1])  # closed before the message, or the cap runs out inside it
def test_one_message_gets_at_most_one_closed_line(monkeypatch, cap):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=cap)
    relay.complete = lambda model, system, prompt: "hi there"
    say(relay, 1, "Kaypoh, Auntie and Ah Lian, hello")
    closed = [p["text"] for _, m, p in calls if m == "sendMessage" and p["text"].endswith(" closed")]
    assert closed == [["kaypoh closed"], ["auntie closed"]][cap]
    asleep = [n for n, m, p in calls if m == "setMessageReaction" and p["reaction"][0]["emoji"] == "😴"]
    assert asleep == [["Auntie", "Ah Lian"], ["Ah Lian"]][cap]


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


# --- a tiny reply to a character gets an emoji, not a reply ---


TINY = ["ok", "lol", "haha"]


@pytest.mark.parametrize("text, tiny", [
    ("ok", True), ("OK!", True), (" lol ", True), ("haha~", True), ("\U0001F602", True), ("\U0001F602 \U0001F602", True),
    ("\u2764\ufe0f", True), ("\U0001F468\u200d\U0001F373", True),
    ("ok?", False), ("ok lah", False), ("lol \U0001F602", False), ("okay", False), ("?", False), ("...", False), ("", False),
])
def test_is_tiny(text, tiny):
    assert is_tiny(text, TINY) is tiny


def test_empty_list_switches_tiny_replies_off():
    assert not is_tiny("ok", []) and not is_tiny("\U0001F602", [])


def tiny_relay(monkeypatch, **extra):
    relay, calls = debate_relay(monkeypatch, **{"tiny_replies": TINY, "reactions": False, **extra})
    relay.generate = lambda *a, **k: pytest.fail("no LLM call for a tiny reply")
    return relay, calls


@pytest.mark.parametrize("extra", [{}, {"daily_call_cap": 0}])
def test_tiny_reply_gets_one_reaction_from_that_character(monkeypatch, extra):
    relay, calls = tiny_relay(monkeypatch, jump_in_chance=1.0, **extra)
    say(relay, 1, "lol", reply_to=L)  # every poller's copy shows the reply
    only_reaction(calls, "Ah Lian", L.reaction_emojis[0])
    assert calls[0][2]["message_id"] == 100 + L.bot_id
    assert "lol" in relay.history.render(-1)


def test_tiny_reply_seen_only_in_a_late_copy_gets_a_reaction_not_a_reply(monkeypatch):
    relay, calls = tiny_relay(monkeypatch)
    msg = debate_update(1, "haha")["message"]
    relay.handle_update({"message": dict(msg, message_id=101)}, A)  # no reply info
    assert calls == []
    quoted = dict(msg, message_id=102, reply_to_message={"from": {"id": K.bot_id}, "text": "hi"})
    relay.handle_update({"message": quoted}, K)
    relay.handle_update({"message": dict(quoted, message_id=103)}, L)
    only_reaction(calls, "Kaypoh", "\U0001F440")


def test_tiny_text_that_is_not_a_reply_is_ordinary_chat(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "k", "Auntie": "a", "Ah Lian": "l"}, tiny_replies=TINY, jump_in_chance=1.0)
    relay.handle_update(debate_update(1, "ok"), K)
    assert len(sent) == 1


def test_longer_reply_to_a_character_still_gets_a_reply(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "k", "Auntie": "a", "Ah Lian": "l"}, tiny_replies=TINY)
    say(relay, 1, "ok but why", reply_to=L)
    assert sent == ["Ah Lian"]

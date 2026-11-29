"""Tests for kopitiam: routing. No network."""

import random
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.routing import mentions, is_named, decide_responders, chain_targets, run_chain, Budget
from helpers import K, A, L, BOTS, FixedRng, names


def pick_responders(*args, **kwargs):
    return decide_responders(*args, **kwargs).bots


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


def test_daily_cap_then_closed_then_resets_at_midnight():
    clock = Clock(datetime(2026, 1, 1, 23, 0))
    b = Budget(daily_cap=2, per_user_per_min=10, now=clock)
    assert [b.take_call(-1) for _ in range(5)] == ["ok", "ok", "closed", "closed", "closed"]
    clock.t = datetime(2026, 1, 2, 0, 1)
    assert b.take_call(-1) == "ok"


def test_daily_cap_is_counted_per_group():
    clock = Clock(datetime(2026, 1, 1, 23, 0))
    b = Budget(daily_cap=2, per_user_per_min=10, now=clock)
    assert [b.take_call(-1) for _ in range(3)] == ["ok", "ok", "closed"]
    assert b.is_closed(-1) and not b.is_closed(-2)
    assert b.remaining(-1) == 0 and b.remaining(-2) == 2
    assert [b.take_call(-2) for _ in range(3)] == ["ok", "ok", "closed"]
    clock.t = datetime(2026, 1, 2, 0, 1)
    assert b.take_call(-1) == "ok" and b.take_call(-2) == "ok"  # both reset at midnight


def test_user_rate_limit_per_minute():
    clock = Clock(datetime(2026, 1, 1, 12, 0, 0))
    b = Budget(daily_cap=100, per_user_per_min=3, now=clock)
    assert [b.allow_user(7) for _ in range(4)] == [True, True, True, False]
    assert b.allow_user(8)  # other users are not affected
    clock.t += timedelta(seconds=61)
    assert b.allow_user(7)


def test_closed_notice_once_per_30_minutes_per_character_and_chat():
    from kopitiam.routing import ClosedNotices
    n = ClosedNotices(30)
    t = datetime(2026, 1, 1, 12, 0)
    assert n.due(-1, "auntie", t)
    assert not n.due(-1, "auntie", t + timedelta(minutes=29))
    assert n.due(-1, "kaypoh", t + timedelta(minutes=1))  # other character
    assert n.due(-2, "auntie", t + timedelta(minutes=1))  # other chat
    assert n.due(-1, "auntie", t + timedelta(minutes=30))  # window over


# --- who answers: one clear set of answerers ---


def test_named_character_answers_alone_even_with_group_word_or_reply():
    for text, reply_to in (("Ah Lian, do you listen to all the uncles?", None), ("yall, Ah Lian first", None), ("ahlian what do you think", 1)):
        got = decide_responders(text, reply_to, BOTS, 1.0, FixedRng(0.0), ("all", "yall"))
        assert (names(got.bots), got.kind) == (["Ah Lian"], "named")


def test_two_names_answer_in_the_order_named():
    got = decide_responders("Ah Lian and Kaypoh, who is right?", None, BOTS, 0.0, FixedRng(0.0))
    assert names(got.bots) == ["Ah Lian", "Kaypoh"]
    got = decide_responders("@kaypoh_bot @ahlian_bot vs Auntie?", None, BOTS, 0.0, FixedRng(0.0))
    assert names(got.bots) == ["Kaypoh", "Ah Lian", "Auntie"]


def test_group_word_gives_all_three_in_random_order():
    got = decide_responders("yall hungry?", None, BOTS, 0.0, random.Random(5), ("all", "yall"))
    assert got.kind == "group" and sorted(names(got.bots)) == sorted(names(BOTS))
    orders = {tuple(names(decide_responders("yall", None, BOTS, 0.0, random.Random(s), ("yall",)).bots)) for s in range(30)}
    assert len(orders) > 1


def test_reply_to_a_character_answers_alone_and_names_nobody_means_chance():
    got = decide_responders("lol true", 2, BOTS, 1.0, FixedRng(0.0))
    assert (names(got.bots), got.kind) == (["Auntie"], "reply")
    assert decide_responders("hello", None, BOTS, 0.0, FixedRng(0.0)).kind == "none"


def test_jump_in_never_picks_the_last_one_to_jump_in():
    rng = random.Random(7)
    for _ in range(200):
        got = decide_responders("hello", None, BOTS, 1.0, rng, avoid="ahlian")
        assert names(got.bots) in (["Kaypoh"], ["Auntie"])


def test_chain_skips_a_character_who_already_answered():
    spoke = []
    texts = {"Kaypoh": "Auntie, you know?", "Auntie": "Kaypoh sia", "Ah Lian": "ok"}
    run_chain([K, A], BOTS, lambda b: spoke.append(b.name) or texts[b.name], max_chain=2)
    assert spoke == ["Kaypoh", "Auntie"]  # Auntie's mention of Kaypoh does not make Kaypoh answer twice


def test_max_chain_one_allows_one_bot_to_bot_reply():
    spoke = []
    texts = {"Kaypoh": "Auntie, you know?", "Auntie": "Ah Lian ah", "Ah Lian": "ok"}
    run_chain([K], BOTS, lambda b: spoke.append(b.name) or texts[b.name], max_chain=1)
    assert spoke == ["Kaypoh", "Auntie"]

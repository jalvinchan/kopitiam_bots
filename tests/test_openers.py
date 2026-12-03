"""Tests for kopitiam: openers. No network."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from kopitiam.llm import LENGTH_RULE
from kopitiam.relay import Relay
from kopitiam.telegram import TelegramError
from kopitiam.openers import OWN_TOPIC_RULE, is_in_group, load_poll_questions, opener_instruction, parse_active_hours, poll_options, should_open
from helpers import BOTS, FixedRng, debate_relay, human_update, make_relay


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
        return "hi"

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
        relay.note_human_activity(-1)  # a friend answered
        relay.last_activity[-1] = relay.now() - timedelta(hours=4)
        relay.maybe_open(-1)
    assert len(spoken) == 2  # limit 2 per day


def test_opener_skips_when_daily_cap_is_used_up(monkeypatch):
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, spoken = opener_relay(monkeypatch, now)
    relay.budget.calls[-1] = relay.budget.daily_cap
    relay.maybe_open(-1)
    assert spoken == []


def test_openers_take_turns(monkeypatch):
    relay, sent = make_relay(monkeypatch, {"Kaypoh": "k", "Auntie": "a", "Ah Lian": "l"})
    relay.active_hours = (datetime.min.time(), datetime.max.time())
    relay.openers_per_day = 99
    for _ in range(4):
        relay.waiting_openers.clear()
        relay.last_activity[-1] = relay.now() - timedelta(hours=9)
        relay.maybe_open(-1)
    assert sent == ["Kaypoh", "Auntie", "Ah Lian", "Kaypoh"]


def test_opener_instruction_has_the_word_limit():
    assert LENGTH_RULE in opener_instruction(datetime(2026, 11, 26, 12, 0))


def media_update(at, kind="photo", is_bot=False):
    """A message with no text, sent at `at` (an aware datetime)."""
    return {"message": {"message_id": 90, "date": int(at.timestamp()), kind: {}, "chat": {"id": -1, "type": "group"},
                        "from": {"id": 7, "is_bot": is_bot, "first_name": "Ali"}}}


@pytest.mark.parametrize("kind", ["photo", "sticker", "voice"])
def test_a_message_without_text_counts_as_activity(monkeypatch, kind):
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, spoken = opener_relay(monkeypatch, now)
    sent_at = relay.now()
    for _ in range(3):  # every bot's poller gets it
        relay.handle_update(media_update(sent_at, kind))
    assert relay.last_activity[-1] == sent_at
    relay.maybe_open(-1)
    assert spoken == [] and relay.history.render(-1) == ""


def test_a_bots_message_without_text_is_not_activity(monkeypatch):
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, _ = opener_relay(monkeypatch, now)
    before = relay.last_activity[-1]
    relay.handle_update(media_update(relay.now(), is_bot=True))
    assert relay.last_activity[-1] == before


# --- no new opener while the last one has no answer ---


def text_update(at):
    update = human_update(1)
    update["message"]["date"] = int(at.timestamp())
    return update


def quiet_hours_later(relay, now):
    now[0] += timedelta(hours=4)
    relay.maybe_open(-1)


def test_no_new_opener_until_a_friend_says_something(monkeypatch, caplog):
    caplog.set_level("INFO", logger="kopitiam")
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, spoken = opener_relay(monkeypatch, now)
    relay.maybe_open(-1)
    quiet_hours_later(relay, now)
    assert len(spoken) == 1
    relay.handle_update(text_update(relay.now()))
    assert "Chat -1 | opener answered" in caplog.messages
    spoken.clear()
    quiet_hours_later(relay, now)
    assert any(instruction for _, instruction in spoken)


def test_only_a_message_sent_after_the_opener_answers_it(monkeypatch):
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, spoken = opener_relay(monkeypatch, now)
    relay.maybe_open(-1)
    relay.handle_update(media_update(relay.now() - timedelta(minutes=1)))  # delivered late
    quiet_hours_later(relay, now)
    assert len(spoken) == 1
    relay.handle_update(media_update(relay.now(), "sticker"))
    quiet_hours_later(relay, now)
    assert len(spoken) == 2


def test_a_failed_opener_does_not_wait_for_an_answer(monkeypatch):
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, _ = opener_relay(monkeypatch, now)
    tries = []
    monkeypatch.setattr(relay, "reply", lambda *a, **k: tries.append(1))
    relay.maybe_open(-1)
    quiet_hours_later(relay, now)
    assert len(tries) == 2 and relay.waiting_openers == {}


# --- opener hours per group ---


@pytest.mark.parametrize("window", ["22:00-01:00", "08:00-24:00", "08:00-23:59:30", "10:00-10:00"])
def test_opener_hours_stay_inside_one_day_and_end_by_2359(window):
    with pytest.raises(ValueError):
        parse_active_hours(window)


def test_latest_opener_hours_are_accepted():
    assert parse_active_hours("22:00-23:59")[1].minute == 59


def test_a_group_with_its_own_hours_does_not_use_the_default(monkeypatch):
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, spoken = opener_relay(monkeypatch, now, group_active_hours={"-1": "21:00-23:59"})
    relay.maybe_open(-1)
    assert spoken == []
    now[0] = now[0].replace(hour=23, minute=30)  # outside the default 08:00-23:00
    relay.maybe_open(-1)
    assert spoken


def test_a_group_without_its_own_hours_uses_the_default(monkeypatch):
    now = [datetime(2026, 11, 26, 23, 30)]
    relay, spoken = opener_relay(monkeypatch, now, group_active_hours={"-2": "21:00-23:59"})
    relay.maybe_open(-1)
    assert spoken == []


def test_opener_instruction_may_pick_up_a_note_about_a_friend_without_reusing_a_tease():
    instruction = opener_instruction(datetime(2026, 11, 26, 12, 0))
    assert "remember something about a friend" in instruction and "Never reuse a tease" in instruction


# --- poll openers ---


def poll_relay(monkeypatch, now, chance=1.0, members=("Ali", "Mei"), **extra):
    relay, spoken = opener_relay(monkeypatch, now, opener_poll_chance=chance, **extra)
    relay.members[-1] = {str(i): name for i, name in enumerate(members)}
    relay.rng = FixedRng(0.1)
    polls = []

    def call(method, **params):
        if method == "getChatMember":
            return {"status": "member"}
        polls.append((method, params))
        return {"message_id": len(polls), "date": 1, "poll": {"id": f"p{len(polls)}"}}

    relay.api = {bot.id: SimpleNamespace(call=call) for bot in BOTS}
    return relay, spoken, polls


def fail_polls(relay):
    """sendPoll fails; other Telegram calls still work."""
    working = relay.api[BOTS[0].id].call

    def call(method, **params):
        if method == "sendPoll":
            raise RuntimeError("down")
        return working(method, **params)

    relay.api = {bot.id: SimpleNamespace(call=call) for bot in BOTS}


def vote(poll_id, option_ids=(0,)):
    return {"poll_answer": {"poll_id": poll_id, "user": {"id": 7, "is_bot": False}, "option_ids": list(option_ids)}}


def test_a_poll_opener_replaces_the_text_opener(monkeypatch, caplog):
    caplog.set_level("INFO", logger="kopitiam")
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, spoken, polls = poll_relay(monkeypatch, now)
    relay.maybe_open(-1)
    assert spoken == [] and len(polls) == 1
    method, params = polls[0]
    assert method == "sendPoll" and params["is_anonymous"] is False
    assert params["question"] == relay.opener_questions[0]
    assert params["options"] == [{"text": "Ali"}, {"text": "Mei"}]
    assert "Chat -1 | Kaypoh starts a chat with a poll" in caplog.messages
    assert f"(poll) {params['question']}" in relay.history.render(-1)


@pytest.mark.parametrize("chance, members", [(0.05, ("Ali", "Mei")), (1.0, ("Ali",)), (1.0, ("Ali", "Ali"))])
def test_the_opener_is_text_when_the_chance_misses_or_there_are_under_two_friends(monkeypatch, chance, members):
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, spoken, polls = poll_relay(monkeypatch, now, chance=chance, members=members)
    relay.maybe_open(-1)
    assert len(spoken) == 1 and polls == []


def test_a_vote_answers_the_poll_opener_once(monkeypatch, caplog):
    caplog.set_level("INFO", logger="kopitiam")
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, _, polls = poll_relay(monkeypatch, now)
    relay.maybe_open(-1)
    quiet_hours_later(relay, now)
    assert len(polls) == 1  # nobody answered yet
    relay.handle_update(vote("p1", option_ids=()))  # a retracted vote
    relay.handle_update(vote("unknown"))
    assert relay.waiting_openers
    relay.handle_update(vote("p1"))
    relay.handle_update(vote("p1", option_ids=(1,)))
    assert relay.waiting_openers == {} and relay.last_activity[-1] == relay.now()
    assert caplog.messages.count("Chat -1 | opener poll voted") == 1


def test_poll_questions_do_not_repeat_until_all_were_asked(monkeypatch):
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, _, polls = poll_relay(monkeypatch, now, openers_per_day=99)
    relay.opener_questions = ["Q1?", "Q2?"]
    for _ in range(3):
        relay.waiting_openers.clear()
        relay.last_activity[-1] = relay.now() - timedelta(hours=4)
        relay.maybe_open(-1)
    assert [p["question"] for _, p in polls] == ["Q1?", "Q2?", "Q1?"]


def test_a_failed_poll_does_not_wait_for_a_vote(monkeypatch):
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, _, _ = poll_relay(monkeypatch, now)
    fail_polls(relay)
    relay.maybe_open(-1)
    assert relay.waiting_openers == {} and relay.opener_polls == {} and relay.history.render(-1) == ""


def test_poll_options_are_at_most_ten_friends():
    members = {str(i): f"Friend {i}" for i in range(14)}
    assert len(poll_options(members, FixedRng(0))) == 10


def test_every_poll_question_fits_telegram():
    questions = load_poll_questions()
    assert len(questions) >= 10 and all(q.startswith("Who is more likely to ") and len(q) <= 300 for q in questions)


def test_no_character_follows_on_an_opener_that_names_one(monkeypatch):
    relay, spoken = opener_relay(monkeypatch, [datetime(2026, 11, 26, 12, 0)], max_chain=2)
    monkeypatch.setattr(relay, "reply", lambda bot, chat_id, instruction=None: spoken.append(bot.name) or "Auntie, Ah Lian, eh?")
    relay.maybe_open(-1)
    assert spoken == ["Kaypoh"]


def test_an_opener_is_told_not_to_answer_another_character(monkeypatch):
    relay, calls = debate_relay(monkeypatch)  # the real reply() and generate()
    relay.clock = lambda tz: datetime(2026, 11, 26, 12, 0, tzinfo=tz)
    relay.history.add(-1, "Auntie", "(poll) Who is more likely to bring an umbrella?")
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "Auntie, your poll very suspicious"
    relay.last_activity = {-1: relay.now() - timedelta(hours=4)}
    relay.maybe_open(-1)
    assert OWN_TOPIC_RULE in prompts[0]
    assert [m for _, m, _ in calls] == ["sendMessage"]  # the opener only, even when it names a character


@pytest.mark.parametrize("telegram_works", [False, True])
def test_a_text_opener_counts_only_when_telegram_took_it(monkeypatch, caplog, telegram_works):
    caplog.set_level("INFO", logger="kopitiam")
    now = [datetime(2026, 11, 26, 12, 0)]
    relay, calls = debate_relay(monkeypatch)  # the real reply() and send()
    relay.clock = lambda tz: now[0].replace(tzinfo=tz)
    relay.last_activity = {-1: relay.now() - timedelta(hours=4)}
    relay.generate = lambda *a, **k: "morning all"
    if not telegram_works:
        relay.api = {}  # every send fails
    relay.maybe_open(-1)
    assert (-1 in relay.waiting_openers) is telegram_works
    assert ("Chat -1 | Kaypoh starts a chat" in caplog.messages) is telegram_works
    assert ("morning all" in relay.history.render(-1)) is telegram_works


def test_a_failed_poll_is_not_logged_as_a_started_chat(monkeypatch, caplog):
    caplog.set_level("INFO", logger="kopitiam")
    relay, _, _ = poll_relay(monkeypatch, [datetime(2026, 11, 26, 9, 0)])
    fail_polls(relay)
    relay.maybe_open(-1)
    assert not any("starts a chat" in message for message in caplog.messages)


@pytest.mark.parametrize("member, here", [
    ({"status": "creator"}, True), ({"status": "administrator"}, True), ({"status": "member"}, True),
    ({"status": "restricted", "is_member": True}, True), ({"status": "restricted", "is_member": False}, False),
    ({"status": "left"}, False), ({"status": "kicked"}, False),
])
def test_is_in_group(member, here):
    assert is_in_group(member) is here


def member_answers(relay, answers):
    """getChatMember answers by user id (an exception is raised); other calls work as before."""
    working = relay.api[BOTS[0].id].call

    def call(method, **params):
        if method != "getChatMember":
            return working(method, **params)
        answer = answers[params["user_id"]]
        if isinstance(answer, Exception):
            raise answer
        return {"status": answer}

    relay.api = {bot.id: SimpleNamespace(call=call) for bot in BOTS}


def test_a_poll_never_names_a_friend_who_left_and_forgets_them(monkeypatch):
    relay, _, polls = poll_relay(monkeypatch, [datetime(2026, 11, 26, 9, 0)], members=("Ali", "Mei", "Zed", "Rae"))
    member_answers(relay, {0: "member", 1: "left", 2: TelegramError("getChatMember: user not found"), 3: "member"})
    relay.maybe_open(-1)
    assert polls[0][1]["options"] == [{"text": "Ali"}, {"text": "Rae"}]
    assert relay.members[-1] == {"0": "Ali", "2": "Zed", "3": "Rae"}  # an error proves nothing: kept, not named


@pytest.mark.parametrize("gone", ["kicked", OSError("network down")])
def test_the_opener_is_text_when_under_two_friends_are_confirmed(monkeypatch, gone):
    relay, spoken, polls = poll_relay(monkeypatch, [datetime(2026, 11, 26, 9, 0)])
    member_answers(relay, {0: "member", 1: gone})
    relay.maybe_open(-1)
    assert polls == [] and len(spoken) == 1


def test_a_text_sent_before_the_opener_does_not_answer_it(monkeypatch):
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, _ = opener_relay(monkeypatch, now)
    relay.maybe_open(-1)
    relay.handle_update(text_update(relay.now() - timedelta(minutes=1)))  # delivered late
    assert -1 in relay.waiting_openers


def restarted(relay):
    """A new relay on the same state file."""
    config = {"settings": dict(allowed_chat_ids=[-1], jump_in_chance=0.0, max_chain=1, max_tokens=10,
                               history_size=30, daily_call_cap=5, user_msgs_per_min=100)}
    again = Relay(config, BOTS, "deepseek", "key", relay.state_path)
    again.clock = relay.clock
    again.last_activity = {-1: again.now() - timedelta(hours=4)}
    return again


def test_the_back_off_survives_a_restart_until_a_friend_answers(monkeypatch):
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, _ = opener_relay(monkeypatch, now)
    relay.maybe_open(-1)
    again = restarted(relay)
    assert again.waiting_openers == relay.waiting_openers != {}
    again.reply = lambda *a, **k: pytest.fail("no new opener while the last one has no answer")
    again.maybe_open(-1)
    again.handle_update(media_update(again.now()))  # a photo answers it, and that is saved too
    assert restarted(again).waiting_openers == {}


def test_a_vote_after_a_restart_answers_the_waiting_poll(monkeypatch):
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, _, _ = poll_relay(monkeypatch, now)
    relay.maybe_open(-1)
    again = restarted(relay)
    again.handle_update(vote("p1"))
    assert again.waiting_openers == {} and restarted(again).waiting_openers == {}


def test_a_vote_on_an_old_poll_is_activity_but_does_not_answer_a_newer_opener(monkeypatch):
    now = [datetime(2026, 11, 26, 9, 0)]
    relay, _, _ = poll_relay(monkeypatch, now)
    relay.maybe_open(-1)  # poll p1, no vote
    relay.note_human_activity(-1)  # a message answers it
    quiet_hours_later(relay, now)  # poll p2
    relay.last_activity[-1] = relay.now() - timedelta(hours=1)
    relay.handle_update(vote("p1"))
    assert relay.waiting_openers[-1].poll_id == "p2" and relay.last_activity[-1] == relay.now()


def test_opener_instruction_forbids_private_or_upsetting_things():
    instruction = opener_instruction(datetime(2026, 11, 26, 12, 0))
    assert "Never raise anything private or upsetting about a friend (break-up, job, health, family)." in instruction

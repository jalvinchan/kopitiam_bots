"""Tests for kopitiam: the topic picker's logic. No network."""

import random
from datetime import datetime, timedelta

from kopitiam.picker import (
    OWN_DATA, OWN_PROMPT, OWN_PROMPT_MENTION, PICKER_PROMPT, TYPING, USED, Picker, PickerBook, choose_topics,
    keyboard, parse_topics, typing_text,
)
from kopitiam.picker_relay import load_topics

NOW = datetime(2026, 1, 1, 12, 0)
LATER = NOW + timedelta(minutes=10)
HOST = {"id": 2}
BEN, CAT = 8, 9


def book():
    b = PickerBook()
    b.add(Picker(-1, 50, ["a", "b", "c"], NOW))
    return b


def tap(b, data="debate:1", debating=False, now=NOW, message_id=50):
    return b.tap(-1, message_id, data, BEN, debating, now)


def test_topic_file_has_about_twenty_short_different_topics():
    topics = load_topics()
    assert 18 <= len(topics) <= 25 and len({t.casefold() for t in topics}) == len(topics)
    assert all(len(t) < 25 for t in topics)


def test_parse_topics_skips_blank_lines():
    assert parse_topics(" a \n\nb\n") == ["a", "b"]


def test_choose_three_topics_never_the_last_one():
    for seed in range(50):
        chosen = choose_topics(["a", "b", "c", "d"], "A", random.Random(seed))
        assert sorted(chosen) == ["b", "c", "d"]
    assert len(set(choose_topics(["a", "b", "c", "d"], None, random.Random(1)))) == 3


def test_a_short_topic_list_gives_what_it_has():
    assert sorted(choose_topics(["a", "b"], None, random.Random(1))) == ["a", "b"]
    assert choose_topics(["a"], "a", random.Random(1)) == []
    assert choose_topics([], None, random.Random(1)) == []


def test_missing_topic_file_warns_and_suggests_nothing(tmp_path, caplog):
    assert load_topics(tmp_path / "debate.txt") == []
    assert "suggests no topics" in caplog.text


def test_keyboard_has_one_button_per_row_and_own_topic_last():
    rows = keyboard(["a", "b", "c"])["inline_keyboard"]
    assert [[btn["text"] for btn in row] for row in rows] == [["a"], ["b"], ["c"], ["✍️ My own topic"]]
    assert [row[0]["callback_data"] for row in rows] == ["debate:0", "debate:1", "debate:2", OWN_DATA]


def test_mention_text_starts_the_own_topic_prompt():
    assert OWN_PROMPT.startswith(OWN_PROMPT_MENTION)


def test_tap_a_topic_uses_the_picker_once():
    b = book()
    result = tap(b)
    assert (result.kind, result.topic, result.picker.state) == ("topic", "b", USED)
    assert tap(b).kind == "ignore"


def test_tap_own_topic_waits_for_that_person():
    b = book()
    result = tap(b, OWN_DATA, now=NOW + timedelta(minutes=9))
    assert (result.kind, result.picker.state, result.picker.typist_id) == ("own", TYPING, BEN)
    assert tap(b, "debate:0").kind == "ignore"
    assert b.expire(LATER) == []  # the 10 minutes start again at this tap


def test_tap_on_an_old_or_unknown_picker_is_closed():
    assert tap(book(), now=LATER).kind == "closed"
    assert tap(book(), message_id=51).kind == "closed"


def test_tap_during_a_debate_is_busy_and_keeps_the_picker_open():
    b = book()
    assert tap(b, debating=True).kind == "busy"
    assert tap(b, OWN_DATA, debating=True).kind == "busy"
    assert tap(b).kind == "topic"


def test_unknown_button_data_is_ignored():
    assert tap(book(), "debate:7").kind == "ignore"


def typing_book():
    """A book whose picker waits for a typed topic; its "What topic?" message is dated 905."""
    b = book()
    picker = tap(b, OWN_DATA).picker
    picker.prompt_sent_at = 905
    return b, picker


QUOTED = {"from": HOST, "date": 905, "text": OWN_PROMPT, "message_id": 12345}  # another bot's id


def test_reply_is_found_by_the_prompts_date_and_text():
    b, picker = typing_book()
    assert b.find_reply(-1, BEN, QUOTED, 2, NOW) is picker
    assert b.find_reply(-2, BEN, QUOTED, 2, NOW) is None
    assert b.find_reply(-1, BEN, {**QUOTED, "from": {"id": 3}}, 2, NOW) is None
    assert b.find_reply(-1, BEN, {**QUOTED, "date": 906}, 2, NOW) is None
    assert b.find_reply(-1, BEN, {**QUOTED, "text": "other line"}, 2, NOW) is None
    assert b.find_reply(-1, BEN, {}, 2, NOW) is None
    assert b.find_reply(-1, BEN, QUOTED, 2, LATER) is None
    picker.state = USED
    assert b.find_reply(-1, BEN, QUOTED, 2, NOW) is None


def test_only_the_tappers_reply_is_a_topic():
    b, _ = typing_book()
    assert b.find_reply(-1, CAT, QUOTED, 2, NOW) is None


def test_reply_to_the_picker_message_is_not_a_topic():
    for text in (PICKER_PROMPT, typing_text("Ben")):
        b, _ = typing_book()
        assert b.find_reply(-1, BEN, {**QUOTED, "text": text}, 2, NOW) is None


def test_close_chat_drops_the_open_and_typing_pickers_of_that_chat_only():
    b = book()
    for chat_id, message_id in ((-1, 51), (-1, 52), (-2, 53)):
        b.add(Picker(chat_id, message_id, ["a", "b", "c"], NOW))
    typing = tap(b, OWN_DATA).picker
    tap(b, message_id=51)  # used
    still_open = b.pickers[-1, 52]
    assert b.close_chat(-1) == [typing, still_open]
    assert set(b.pickers) == {(-1, 51), (-2, 53)}
    assert tap(b, message_id=52).kind == "closed"


def test_expire_returns_unused_pickers_and_drops_all():
    b = book()
    for message_id in (51, 52):
        b.add(Picker(-1, message_id, ["a", "b", "c"], NOW))
    waiting = tap(b, OWN_DATA).picker
    tap(b, message_id=51)  # used: its buttons are gone already
    still_open = b.pickers[-1, 52]
    assert b.expire(NOW) == []
    assert b.expire(LATER) == [waiting, still_open]
    assert b.pickers == {}


def test_expire_drops_held_copies_older_than_the_picker_life():
    b = PickerBook()
    b.hold("old", "kaypoh", 11, NOW)
    b.hold("old", "ahlian", 12, NOW + timedelta(minutes=9))  # the age counts from the first copy
    b.hold("new", "kaypoh", 13, NOW + timedelta(minutes=1))
    b.expire(LATER)
    assert b.held == {"new": {"kaypoh": 13}} and list(b.held_since) == ["new"]
    assert b.release("new") == {"kaypoh": 13} and b.held == {} and b.held_since == {}
    assert b.release("unknown") == {}

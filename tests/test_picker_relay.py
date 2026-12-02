"""Tests for kopitiam: the topic picker on the relay. Fake Telegram, no network."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from helpers import A, K, debate_relay, debate_update
from kopitiam.picker import BUSY_TEXT, CLOSED_TEXT, OWN_PROMPT, PICKER_PROMPT


@pytest.fixture
def group(monkeypatch):
    """A relay whose debates are recorded, not run."""
    relay, calls = debate_relay(monkeypatch)
    relay.complete = lambda *a, **k: pytest.fail("no LLM call expected")
    started = []
    monkeypatch.setattr("threading.Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: started.append(args)))
    return SimpleNamespace(relay=relay, calls=calls, started=started)


def of(group, method):
    return [p for _, m, p in group.calls if m == method]


def open_picker(group, i=1, text="/debate"):
    group.relay.handle_update(debate_update(i, text), K)
    picker = list(group.relay.pickers.pickers.values())[-1]
    group.calls.clear()
    return picker


def tap(group, picker, data="debate:0", name="Ben", user_id=7):
    query = {"id": "q", "data": data, "from": {"id": user_id, "is_bot": False, "first_name": name},
             "message": {"message_id": picker.message_id, "chat": {"id": -1, "type": "group"}}}
    group.relay.handle_update({"update_id": 1, "callback_query": query}, A)


def reply(i, text, date, quoted_text):
    update = debate_update(i, text)
    update["message"]["reply_to_message"] = {"from": {"id": A.bot_id}, "date": date, "text": quoted_text}
    return update


def later(group, minutes):
    at = group.relay.now() + timedelta(minutes=minutes)
    group.relay.clock = lambda tz: at


def test_bare_debate_posts_the_picker_from_auntie(group):
    group.relay.handle_update(debate_update(1, "/debate"), K)
    [(name, method, params)] = group.calls
    assert (name, method, params["text"]) == ("Auntie", "sendMessage", PICKER_PROMPT)
    assert len(params["reply_markup"]["inline_keyboard"]) == 4
    assert group.started == []


def test_typed_debate_has_no_picker_and_its_topic_is_not_suggested_next(group):
    group.relay.debate_topics = ["Kopi vs teh", "b", "c", "d"]
    group.relay.handle_update(debate_update(1, "/debate kopi VS teh"), K)
    assert group.relay.pickers.pickers == {} and len(group.started) == 1
    picker = open_picker(group, 2)
    assert sorted(picker.topics) == ["b", "c", "d"]


def test_tap_topic_edits_the_picker_and_starts_the_debate(group):
    picker = open_picker(group)
    topic = picker.topics[0]
    tap(group, picker)
    assert of(group, "answerCallbackQuery") == [{"callback_query_id": "q"}]
    assert of(group, "editMessageText") == [
        {"chat_id": -1, "message_id": picker.message_id, "text": f"Topic: {topic} (picked by Ben)"}
    ]
    assert group.relay.last_topic[-1] == topic and len(group.started) == 1
    group.calls.clear()
    tap(group, picker)  # a used picker does nothing
    assert [m for _, m, _ in group.calls] == ["answerCallbackQuery"] and len(group.started) == 1


def test_own_topic_mentions_the_tapper_and_their_reply_starts_the_debate(group):
    picker = open_picker(group)
    tap(group, picker, "debate:own", name="Ali")
    assert of(group, "editMessageText")[0]["text"] == "Ali is giving a topic…"
    [prompt] = of(group, "sendMessage")
    assert prompt["text"] == OWN_PROMPT and prompt["reply_markup"] == {"force_reply": True, "selective": True}
    assert prompt["entities"][0]["type"] == "text_mention" and prompt["entities"][0]["user"]["id"] == 7
    group.calls.clear()
    group.relay.handle_update(reply(2, "Kaypoh  vs\nAh Lian", picker.prompt_sent_at, OWN_PROMPT), K)
    assert of(group, "editMessageText")[0]["text"] == "Topic: Kaypoh vs Ah Lian (picked by Ali)"
    assert len(group.started) == 1
    assert len(of(group, "sendMessage")) == 1  # only the opening: naming characters in a topic is not chat


def own_topic(group):
    """A picker after Ben tapped "My own topic", and the quoted date of its "What topic?" message."""
    picker = open_picker(group)
    tap(group, picker, "debate:own")
    group.calls.clear()
    return picker


def topic_reply(group, picker, i, text, bot=K):
    group.relay.handle_update(reply(i, text, picker.prompt_sent_at, OWN_PROMPT), bot)


def test_reply_to_the_picker_message_is_normal_chat(group):
    chatted = []
    group.relay.reply = lambda bot, *a, **k: chatted.append(bot.name)
    picker = open_picker(group)
    group.relay.handle_update(reply(2, "wah so many choices", 5001, PICKER_PROMPT), K)
    assert chatted == ["Auntie"] and group.started == [] and of(group, "editMessageText") == []
    assert group.relay.pickers.pickers[-1, picker.message_id] is picker


def test_topic_reply_starts_one_debate_across_bot_copies(group):
    picker = own_topic(group)
    for bot in group.relay.bots:
        topic_reply(group, picker, 2, "teh vs kopi", bot)
    assert len(group.started) == 1 and len(of(group, "editMessageText")) == 1


def test_someone_elses_reply_to_what_topic_is_normal_chat(group):
    chatted = []
    group.relay.reply = lambda bot, *a, **k: chatted.append(bot.name)
    picker = open_picker(group)
    tap(group, picker, "debate:own", user_id=8)  # Ali (user 7) did not tap
    group.calls.clear()
    topic_reply(group, picker, 2, "teh vs kopi")
    assert chatted == ["Auntie"] and group.started == [] and of(group, "editMessageText") == []
    group.relay.handle_update(debate_update(3, "durian or not"), K)  # the same, with reply info in a late copy only
    topic_reply(group, picker, 3, "durian or not", A)
    assert group.started == [] and of(group, "editMessageText") == []


def test_reply_info_only_in_a_late_copy_still_starts_the_debate(group):
    picker = own_topic(group)
    group.relay.handle_update(debate_update(2, "teh vs kopi"), K)
    assert group.started == []
    topic_reply(group, picker, 2, "teh vs kopi", A)
    topic_reply(group, picker, 2, "teh vs kopi", A)
    assert len(group.started) == 1


def test_tap_or_reply_during_a_debate(group):
    picker = open_picker(group)
    group.relay.debating.add(-1)
    tap(group, picker)
    assert [(m, p.get("text")) for _, m, p in group.calls] == [("answerCallbackQuery", BUSY_TEXT)]
    group.relay.debating.clear()
    tap(group, picker, "debate:own")
    group.relay.debating.add(-1)
    group.calls.clear()
    topic_reply(group, picker, 2, "teh")
    assert [p["text"] for p in of(group, "sendMessage")] == ["wait lah"]
    assert of(group, "editMessageText") == [] and group.started == []


def test_tap_on_an_old_picker_shows_only_a_popup(group):
    picker = open_picker(group)
    later(group, 11)
    tap(group, picker)
    assert [(m, p.get("text")) for _, m, p in group.calls] == [("answerCallbackQuery", CLOSED_TEXT)]
    assert group.started == []


def test_no_typed_topic_in_time_closes_the_picker(group):
    picker = open_picker(group)
    tap(group, picker, "debate:own")
    group.calls.clear()
    group.relay.close_expired_pickers()
    assert group.calls == []
    later(group, 11)
    group.relay.close_expired_pickers()
    group.relay.close_expired_pickers()
    assert [(m, p["text"]) for _, m, p in group.calls] == [("editMessageText", CLOSED_TEXT)]


def test_tap_from_an_unlisted_chat_is_answered_and_nothing_else(group):
    picker = open_picker(group)
    group.relay.allowed = set()
    tap(group, picker)
    assert [m for _, m, _ in group.calls] == ["answerCallbackQuery"] and group.started == []


def test_failed_picker_send_keeps_no_picker(group):
    def fail(method, **params):
        raise RuntimeError("down")

    group.relay.api[A.id] = SimpleNamespace(call=fail)
    group.relay.handle_update(debate_update(1, "/debate"), K)
    assert group.relay.pickers.pickers == {}


def test_an_old_open_picker_is_edited_to_the_closed_text(group):
    picker = open_picker(group)
    later(group, 11)
    group.relay.close_expired_pickers()
    assert [(m, p["message_id"], p["text"]) for _, m, p in group.calls] == [("editMessageText", picker.message_id, CLOSED_TEXT)]
    group.calls.clear()
    tap(group, picker)  # a tap that was already on its way
    assert [(m, p.get("text")) for _, m, p in group.calls] == [("answerCallbackQuery", CLOSED_TEXT)]


def test_picker_without_suggested_topics_has_only_the_own_topic_button(group):
    group.relay.debate_topics = []
    group.relay.handle_update(debate_update(1, "/debate"), K)
    [params] = of(group, "sendMessage")
    assert [[b["callback_data"] for b in row] for row in params["reply_markup"]["inline_keyboard"]] == [["debate:own"]]

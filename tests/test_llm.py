"""Tests for kopitiam: llm. No network."""

import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from kopitiam.ask import ask_instruction
from kopitiam.debate import turn_instruction
from kopitiam.llm import LENGTH_RULE, REPEAT_REMINDER, REPLY_LENGTH_RULE, NetworkError, pick_provider, with_retries
from kopitiam.routing import reply_reason
from helpers import K, A, L, make_relay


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


# --- retries on network errors ---


class Flaky:
    """A call that raises the given errors in turn, then returns "ok"."""

    def __init__(self, *errors):
        self.errors = list(errors)
        self.tries = 0

    def __call__(self):
        self.tries += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


def test_retry_after_network_errors_then_success():
    waits = []
    call = Flaky(httpx.ConnectError("x"), httpx.ReadError("x"))
    assert with_retries(call, sleep=waits.append, clock=lambda: 0) == "ok"
    assert call.tries == 3 and waits == [1, 3]


def test_network_error_on_every_try_raises_network_error_after_three_tries():
    call = Flaky(*[httpx.ConnectError("x")] * 5)
    with pytest.raises(NetworkError):
        with_retries(call, sleep=lambda s: None, clock=lambda: 0)
    assert call.tries == 3


def test_other_errors_are_not_retried():
    call = Flaky(RuntimeError("bad answer"))
    with pytest.raises(RuntimeError):
        with_retries(call, sleep=lambda s: None, clock=lambda: 0)
    assert call.tries == 1


def test_no_retry_when_the_first_try_took_too_long():
    # The laptop slept during the call: a retry would answer far too late
    times = iter([0, 600])
    call = Flaky(httpx.ReadError("x"))
    with pytest.raises(NetworkError):
        with_retries(call, sleep=lambda s: None, clock=lambda: next(times))
    assert call.tries == 1


def test_claude_connection_error_counts_as_network_error():
    anthropic = pytest.importorskip("anthropic")
    call = Flaky(anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.invalid")))
    assert with_retries(call, sleep=lambda s: None, clock=lambda: 0) == "ok"


def test_claude_client_has_no_sdk_retries(monkeypatch, tmp_path):
    # with_retries retries; SDK retries on top would multiply the tries, all under the relay lock
    anthropic = pytest.importorskip("anthropic")
    from kopitiam.relay import Relay

    built = []
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: built.append(kw))
    settings = dict(allowed_chat_ids=[-1], jump_in_chance=0.0, max_chain=1, max_tokens=10,
                    history_size=30, daily_call_cap=100, user_msgs_per_min=100)
    Relay({"settings": settings}, [K, A, L], "claude", "key", tmp_path / "state.json")
    assert built[0]["max_retries"] == 0


# --- word limit ---


def test_normal_reply_has_the_word_limit_and_an_instructed_one_does_not(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append(prompt) or "hi"
    bot = SimpleNamespace(id="auntie", name="Auntie", model="m", persona="p", text_emojis=())
    relay.generate(bot, -1)
    relay.generate(bot, -1, turn_instruction("kopi", "yes", 1, first=True))
    relay.generate(bot, -1, ask_instruction("a fact"))
    assert seen[0].splitlines()[-2] == f"{REPEAT_REMINDER} {REPLY_LENGTH_RULE}"
    assert all(LENGTH_RULE not in prompt and REPEAT_REMINDER in prompt for prompt in seen[1:])


def test_a_reply_may_be_longer_only_when_a_friend_asks_for_detail():
    assert REPLY_LENGTH_RULE.startswith(LENGTH_RULE)  # normal chat keeps the short rule
    assert "steps, a recipe or an explanation" in REPLY_LENGTH_RULE and "80 words" in REPLY_LENGTH_RULE
    shared = Path(__file__).resolve().parent.parent / "personas" / "_shared.md"
    assert "80 words" in shared.read_text(encoding="utf-8")


def test_persona_files_give_no_line_counts_that_disagree_with_the_word_limit():
    personas = Path(__file__).resolve().parent.parent / "personas"
    assert "25 words" in (personas / "_shared.md").read_text(encoding="utf-8")
    for path in personas.glob("*.md"):
        assert not re.search(r"\b(1|2|one|two|three)\b[^.\n]*\blines\b", path.read_text(encoding="utf-8"), re.IGNORECASE), path.name

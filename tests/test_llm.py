"""Tests for kopitiam: llm. No network."""

import pytest
from kopitiam.routing import reply_reason
from kopitiam.llm import pick_provider
from helpers import K, A, L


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

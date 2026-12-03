"""LLM provider choice and calls (DeepSeek or Claude), and the prompt for one reply."""

import logging
import time
from zoneinfo import ZoneInfo

import httpx

from .characters import clean_reply, enforce_emoji, now_line, pick_event
from .state import members_line, notes_line



log = logging.getLogger("kopitiam")

RETRY_WAITS_S = (1, 3)  # wait before each retry of a call that failed on the network
RETRY_WINDOW_S = 30  # no retry once this long (wall clock) has passed since the first try: the reply would come too late


class NetworkError(Exception):
    """The LLM call failed on the network on every try."""


def is_network_error(error):
    """True for a dropped or timed-out connection (DeepSeek through httpx, or the Anthropic SDK)."""
    if isinstance(error, httpx.TransportError):
        return True
    try:
        import anthropic
    except ImportError:
        return False
    return isinstance(error, anthropic.APIConnectionError)  # also covers APITimeoutError


def with_retries(call, sleep=None, clock=None, waits=RETRY_WAITS_S, window=RETRY_WINDOW_S, what="LLM"):
    """Return call(). After a network error, wait and try again, once per entry in `waits`, while less than
    `window` seconds have passed since the first try. `clock` is wall-clock time, so a laptop that slept
    during the call counts as late. Raises NetworkError when every try failed; other errors pass through.
    `what` names the service in the log line."""
    sleep, clock = sleep or time.sleep, clock or time.time
    start = clock()
    for wait in (*waits, None):
        try:
            return call()
        except Exception as e:
            if not is_network_error(e):
                raise
            if wait is None or clock() - start + wait >= window:
                raise NetworkError(type(e).__name__) from e
            log.info("%s network error (%s): trying again in %ss", what, type(e).__name__, wait)
            sleep(wait)


PROVIDER_KEYS = {"deepseek": "DEEPSEEK_API_KEY", "claude": "ANTHROPIC_API_KEY"}
CLAUDE_MODEL = "claude-haiku-5-5"


def pick_provider(settings):
    """Return (provider, key env var, default model) from config settings. Default: deepseek."""
    provider = settings.get("provider", "deepseek")
    if provider not in PROVIDER_KEYS:
        raise ValueError(f"provider must be one of {sorted(PROVIDER_KEYS)}, got {provider!r}")
    default_model = settings["default_model"] if provider == "deepseek" else settings.get("claude_model", CLAUDE_MODEL)
    return provider, PROVIDER_KEYS[provider], default_model


# Said last, where the model pays most attention; the persona files say it too, but replies still repeated.
REPEAT_REMINDER = (
    "Do not repeat a goodnight or rest line, tease, question or phrase already used in the chat above; "
    "answer a real question before teasing."
)
LENGTH_RULE = "Keep it to about 25 words at most; one sentence is fine."
# Added to the reminder for normal replies. A request with its own instruction (debate, /ask, news) has its own length.
REPLY_LENGTH_RULE = (
    f"{LENGTH_RULE} Only when the friend you are answering clearly asks for detail, steps, a recipe or an explanation: "
    "give all of it now in this one message, up to about 80 words, in plain sentences. Do not put it off or cut it short."
)


class LlmMixin:
    """Relay methods that build the prompt and call the provider."""

    def system_prompt(self, bot):
        others = ", ".join(b.name for b in self.bots if b is not bot)
        return (
            f"{bot.persona}\n\nYou are {bot.name}. The other characters in this group: {others}. "
            "Call them by name, never by a Telegram handle. Everyone else is a human friend."
        )

    def event_line(self, bot):
        """'Background ...: <event>\n' for this character, or '' (switched off or no events)."""
        if not self.events_on:
            return ""
        event = pick_event(getattr(bot, "events", ()), self.clock(ZoneInfo(self.timezone)).date(), bot.name)
        return f"Background (do not mention unless it fits): today for you: {event}\n" if event else ""

    def generate(self, bot, chat_id, instruction=None):
        reminder = REPEAT_REMINDER if instruction else f"{REPEAT_REMINDER} {REPLY_LENGTH_RULE}"
        prompt = (
            "Group chat so far (newest last):\n"
            f"{self.history.render(chat_id)}\n\n"
            f"{members_line(self.members.get(chat_id, {}))}"
            f"{notes_line(self.notes.get(chat_id, {}).get(bot.id, []))}"
            f"{self.event_line(bot)}"
            f"{now_line(self.now())}\n"
            f"{reminder}\n"
            f"Write {bot.name}'s next message. {instruction + ' ' if instruction else ''}Reply with the message text only."
        )
        text = self.complete(bot.model, self.system_prompt(bot), prompt)
        return enforce_emoji(clean_reply(text, bot.name), bot.text_emojis) or None

    def complete(self, model, system, prompt, max_tokens=None):
        """One provider call (`self.call_provider`), tried again on network errors (see with_retries)."""
        return with_retries(lambda: self.call_provider(model, system, prompt, max_tokens))

    def complete_deepseek(self, model, system, prompt, max_tokens=None):
        resp = self.llm.post(
            "/chat/completions",
            json={
                "model": model,
                "max_tokens": max_tokens or self.max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "thinking": {"type": "disabled"},  # thinking is on by default; short chat replies do not need it
            },
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"].get("content") or ""

    def complete_claude(self, model, system, prompt, max_tokens=None):
        resp = self.llm.messages.create(
            model=model,
            max_tokens=max_tokens or self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            thinking={"type": "disabled"},  # allowed on Haiku 5.5 at effort high or below; short chat replies do not need it
        )
        return "".join(b.text for b in resp.content if b.type == "text")

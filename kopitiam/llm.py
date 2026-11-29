"""LLM provider choice and calls (DeepSeek or Claude), and the prompt for one reply."""

from zoneinfo import ZoneInfo

from .characters import clean_reply, enforce_emoji, format_now, pick_event
from .state import members_line, notes_line



PROVIDER_KEYS = {"deepseek": "DEEPSEEK_API_KEY", "claude": "ANTHROPIC_API_KEY"}
CLAUDE_MODEL = "claude-haiku-5-5"


def pick_provider(settings):
    """Return (provider, key env var, default model) from config settings. Default: deepseek."""
    provider = settings.get("provider", "deepseek")
    if provider not in PROVIDER_KEYS:
        raise ValueError(f"provider must be one of {sorted(PROVIDER_KEYS)}, got {provider!r}")
    default_model = settings["default_model"] if provider == "deepseek" else settings.get("claude_model", CLAUDE_MODEL)
    return provider, PROVIDER_KEYS[provider], default_model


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
        prompt = (
            "Group chat so far (newest last):\n"
            f"{self.history.render(chat_id)}\n\n"
            f"{members_line(self.members.get(chat_id, {}))}"
            f"{notes_line(self.notes.get(chat_id, {}).get(bot.id, []))}"
            f"{self.event_line(bot)}"
            f"Current time, for reference only; mention it only if asked or clearly relevant: {format_now(self.clock(ZoneInfo(self.timezone)), self.timezone)}\n"
            f"Write {bot.name}'s next message. {instruction + ' ' if instruction else ''}Reply with the message text only."
        )
        text = self.complete(bot.model, self.system_prompt(bot), prompt)
        return enforce_emoji(clean_reply(text, bot.name), bot.text_emojis) or None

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

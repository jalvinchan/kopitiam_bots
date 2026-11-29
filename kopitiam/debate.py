"""/debate: parsing and the group debate."""

import logging
import re
import threading

log = logging.getLogger("kopitiam")


DEBATE_HINT = "Debate what? Type /debate kopi vs teh lah 😏"


def parse_debate(text, usernames):
    """Topic of a '/debate <topic>' message (also '/debate@<one of our bots> <topic>').

    Returns "" for a bare '/debate' with no topic, and None when the text is not a debate command."""
    m = re.match(r"/debate(?:@(\w+))?(?:\s+(\S.*))?$", text.strip(), re.IGNORECASE | re.DOTALL)
    if not m or (m.group(1) and m.group(1).lower() not in {u.lower() for u in usernames}):
        return None
    return " ".join((m.group(2) or "").split())[:200]


class DebateMixin:
    """Relay methods for /debate."""

    def start_debate(self, chat_id, topic):
        """Called with the lock held. Starts a debate in its own thread, or answers with one canned line."""
        speaker = self.rng.choice(self.bots)
        if self.budget.is_closed(chat_id):
            self.say_fixed(self.auntie, chat_id, self.auntie.closed_line)
        elif chat_id in self.debating:
            self.say_fixed(speaker, chat_id, speaker.busy_line)
        elif self.budget.remaining(chat_id) < self.debate_rounds * len(self.bots):
            self.say_fixed(speaker, chat_id, speaker.refuse_line)
        else:
            self.debating.add(chat_id)
            log.info("Chat %s | debate starts: %r", chat_id, topic)
            threading.Thread(target=self.run_debate, args=(chat_id, topic), daemon=True).start()

    def run_debate(self, chat_id, topic):
        """Each round, every character speaks once in turn. Takes the lock one line at a time so chat goes on."""
        try:
            for round_no in range(1, self.debate_rounds + 1):
                for bot in self.bots:
                    instruction = (
                        f"We are in a debate on this topic: {topic}. This is round {round_no} of {self.debate_rounds}. "
                        "Take your own side as your character and answer what the others said. Keep it to one or two short lines."
                    )
                    with self.lock:
                        self.reply(bot, chat_id, instruction, direct=True)
            judge = next((b for b in self.bots if b.polls), None)
            if judge:
                with self.lock:
                    self.send_poll(judge, chat_id, "Who won?", [b.name for b in self.bots])
        except Exception as e:
            log.warning("Debate error: %s", type(e).__name__)
        finally:
            self.debating.discard(chat_id)

"""The "Ask what?" reply box of a bare /ask: its text and whose reply it waits for. No I/O."""

from .picker import PICKER_LIFE

ASK_PROMPT = "Ask what? Reply here 👇"
ASK_PROMPT_MENTION = "Ask what?"  # the part of ASK_PROMPT that carries the text mention


class AskBoxes:
    """The open boxes, in memory only: one per person per chat (the newest), open as long as a picker."""

    def __init__(self):
        self.boxes = {}  # (chat id, user id) -> (opened at, Telegram date of the "Ask what?" message)

    def open(self, chat_id, user_id, sent_at, now):
        self.boxes[chat_id, user_id] = (now, sent_at)

    def awaits(self, chat_id, user_id, now):
        box = self.boxes.get((chat_id, user_id))
        return box is not None and now - box[0] < PICKER_LIFE

    def take(self, chat_id, user_id, quoted, host_id, now):
        """True, and the box is used up, when this user's reply to `quoted` answers their box. `quoted` is
        Telegram's reply_to_message: found by its date and text, because its id can differ between bots."""
        if not self.awaits(chat_id, user_id, now) or (quoted.get("from") or {}).get("id") != host_id:
            return False
        if (quoted.get("date"), quoted.get("text")) != (self.boxes[chat_id, user_id][1], ASK_PROMPT):
            return False
        del self.boxes[chat_id, user_id]
        return True

    def expire(self, now):
        self.boxes = {key: box for key, box in self.boxes.items() if now - box[0] < PICKER_LIFE}

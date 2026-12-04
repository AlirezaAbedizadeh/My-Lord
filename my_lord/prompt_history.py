"""Session history for user questions, separate from CLI confirmation replies."""
from prompt_toolkit.history import InMemoryHistory


class QuestionHistory(InMemoryHistory):
    def append_string(self, string):
        # PromptSession also reads confirmations and internal wake-up messages.
        pass

    def remember(self, text):
        if text.strip() and (not self._loaded_strings or text != self._loaded_strings[0]):
            super().append_string(text)

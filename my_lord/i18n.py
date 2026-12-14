"""Language selection for My Lord's built-in messages."""

_language = "fa"
_aliases = {"fa": "fa", "persian": "fa", "en": "en", "english": "en"}


def normalize_language(value: str) -> str:
    try:
        return _aliases[value.strip().casefold()]
    except KeyError:
        raise ValueError("Choose fa (Persian) or en (English).") from None


def set_language(value: str) -> None:
    global _language
    _language = normalize_language(value)


def get_language() -> str:
    return _language


class LocalizedText(str):
    """A display string that can be rendered again after switching languages."""

    def __new__(cls, persian: str, english: str):
        text = super().__new__(cls, english if get_language() == "en" else persian)
        text.persian = persian
        text.english = english
        return text

    def __getnewargs__(self):
        return self.persian, self.english


def tr(persian: str, english: str) -> LocalizedText:
    return LocalizedText(persian, english)


def current_text(text: str) -> str:
    if isinstance(text, LocalizedText):
        return text.english if get_language() == "en" else text.persian
    return text

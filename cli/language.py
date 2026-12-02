import os


def text(russian: str, english: str) -> str:
    """Translate application-owned UI; never reinterpret user text or model output."""
    return english if os.getenv('PRIVATEAI_LANGUAGE', 'ru').lower() == 'en' else russian

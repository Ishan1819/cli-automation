import re


def normalize_phone(value: str) -> str | None:
    value = value.strip()
    if value.casefold().startswith("whatsapp:"):
        value = value[len("whatsapp:") :].strip()
    if value.startswith("00"):
        value = f"+{value[2:]}"
    if not value.startswith("+"):
        return None

    digits = re.sub(r"\D", "", value)
    if not 8 <= len(digits) <= 15 or digits.startswith("0"):
        return None
    return f"+{digits}"

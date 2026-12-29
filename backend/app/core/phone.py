import re

from app.core.config import get_settings


def normalize_phone(value: str) -> str | None:
    value = value.strip()
    if value.casefold().startswith("whatsapp:"):
        value = value[len("whatsapp:") :].strip()
    if value.startswith("00"):
        value = f"+{value[2:]}"

    digits = re.sub(r"\D", "", value)
    if not value.startswith("+"):
        country_code = re.sub(r"\D", "", get_settings().phone_default_country_code)
        if len(digits) != 10 or not 1 <= len(country_code) <= 3:
            return None
        digits = f"{country_code}{digits}"
    if not 8 <= len(digits) <= 15 or digits.startswith("0"):
        return None
    return f"+{digits}"

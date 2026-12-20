"""Conservative matching of explicit public requests for Rehy services."""

import re
from dataclasses import dataclass


REQUEST = re.compile(
    r"\b(ищу|ищем|нужен|нужна|нужны|нужно|необходимо|требуется|требуются|посоветуйте|"
    r"порекомендуйте|подскажите\s+исполнителя|кто\s+может|кто\s+сделает|"
    r"закажу|заказать|ищем\s+подрядчика)\b",
    re.IGNORECASE,
)
SERVICE = re.compile(
    r"\b(бота?|юзербота?|mini\s?app|мини[ -]?апп|сайт[а-я]*|"
    r"каталог[а-я]*|витрин[а-я]*|автоматизац[а-я]*|интеграц[а-я]*|"
    r"парсер[а-я]*|мониторинг[а-я]*|crm|црм)\b",
    re.IGNORECASE,
)
RETAIL = re.compile(
    r"\b(магазин[а-я]*|товар[а-я]*|каталог[а-я]*|витрин[а-я]*|"
    r"ассортимент[а-я]*|наличи[а-я]*)\b",
    re.IGNORECASE,
)
BLOCK = re.compile(
    r"\b(резюме|ищу\s+работу|ищем\s+сотрудника|"
    r"бесплатно|накрут[а-я]*|спам[а-я]*|обход[а-я]*\s+блокиров[а-я]*)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Match:
    segment: str
    reason: str


def match_signal(text: str) -> Match | None:
    """Return a candidate only when a public post asks for a relevant service."""
    normalized = " ".join(text.split())
    if not normalized or len(normalized) > 4000 or BLOCK.search(normalized):
        return None
    request = REQUEST.search(normalized)
    service = SERVICE.search(normalized)
    if not request or not service:
        return None
    segment = "retail" if RETAIL.search(normalized) else "telegram_automation"
    return Match(segment, f"{request.group(0)} + {service.group(0)}")

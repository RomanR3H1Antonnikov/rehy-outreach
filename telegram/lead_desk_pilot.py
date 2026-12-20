"""Read public project requests and import separately reviewed research cards."""

import argparse
import asyncio
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from matching import match_signal


STREAMS = {"request", "observation", "partner"}
ROUTES = {"published_reply", "partner_channel", "introduction", "consent"}
EXCLUDE = re.compile(r"исполнитель найден|вакансия закрыта|работа в штат|" r"полная занятость|тип работы:\s*постоянная|^\s*резюме", re.I)


async def scan(channels: list[str], output: Path, limit: int) -> None:
    from telethon import TelegramClient
    from telethon.tl.types import Channel

    client = TelegramClient(os.environ["SESSION_PATH"], int(os.environ["TG_API_ID"]),
                            os.environ["TG_API_HASH"], receive_updates=False,
                            flood_sleep_threshold=0, connection_retries=2)
    client.session.save_entities = False
    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
    cards = {}
    errors = 0
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise SystemExit("Telegram session is not authorized.")
        for name in dict.fromkeys(channels):
            try:
                entity = await client.get_entity(name)
                if not isinstance(entity, Channel) or not entity.broadcast or not entity.username:
                    raise ValueError("a public broadcast channel is required")
                scanned, matched = 0, 0
                latest = None
                async for message in client.iter_messages(entity, limit=limit):
                    latest = latest or message.date.isoformat()
                    if message.date < cutoff:
                        break
                    scanned += 1
                    body = message.raw_text or ""
                    match = match_signal(body)
                    if not match or EXCLUDE.search(body):
                        continue
                    matched += 1
                    key = f"{entity.id}:{message.id}"
                    cards[key] = {
                        "key": key, "stream": "request", "review": "pending",
                        "source_url": f"https://t.me/{entity.username}/{message.id}",
                        "published_at": message.date.isoformat(), "match": match.reason,
                    }
                print(f"{name}: checked={scanned}, candidates={matched}, newest={latest}", flush=True)
            except Exception as error:
                errors += 1
                print(f"{name}: {type(error).__name__}", flush=True)
                if type(error).__name__ in {"FloodWaitError", "FrozenMethodInvalidError"}:
                    break
    finally:
        await client.disconnect()
    with output.open("x", encoding="utf-8") as file:
        json.dump(list(cards.values()), file, ensure_ascii=False, indent=2)
    print(f"Staged {len(cards)} candidates; {errors} source errors.")
    if errors:
        raise SystemExit(2)


def reviewed_payload(card: dict) -> dict:
    if card.get("review") != "approved" or card.get("stream") not in STREAMS:
        raise ValueError("A known stream and explicit review approval are required.")
    required = ("company_name", "source_url", "observation", "role", "role_evidence", "route_url", "checked_at", "role_confidence")
    for field in required:
        if not isinstance(card.get(field), str) or not card[field].strip():
            raise ValueError(f"Missing evidence: {field}")
    for field in ("source_url", "role_evidence", "route_url"):
        url = urlparse(card[field])
        if url.scheme != "https" or not url.hostname or url.username:
            raise ValueError(f"Invalid evidence URL: {field}")
    checked = datetime.fromisoformat(card["checked_at"])
    if checked.tzinfo is None or not timedelta(0) <= datetime.now(timezone.utc) - checked <= timedelta(days=14):
        raise ValueError("Review timestamp must be current and include a timezone.")
    if card.get("route_kind") not in ROUTES or card["role_confidence"] not in {"confirmed", "request_author"}:
        raise ValueError("Verified role and an appropriate business route are required.")
    if card["role_confidence"] == "request_author" and (card["stream"], card["route_kind"]) != ("request", "published_reply"):
        raise ValueError("Request author is only valid for a published reply route.")
    return {
        "company_name": card["company_name"], "niche": card.get("niche") or "Пилот Rehy",
        "source": "manual", "source_url": card["source_url"],
        "pain_signal": f"{card['observation']} | Роль: {card['role']} | Канал: {card['route_url']}",
        "signals": {"rehy_pilot": {field: card[field] for field in (*required, "stream", "route_kind")}},
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def import_cards(path: Path, apply: bool) -> None:
    cards = json.loads(path.read_text(encoding="utf-8-sig"))
    payloads = [reviewed_payload(card) for card in cards if card.get("review") == "approved"]
    if not apply:
        print(f"Ready for Lead Desk: {len(payloads)}; pending or rejected: {len(cards) - len(payloads)}")
        return
    token = os.environ["LEAD_DESK_API_TOKEN"]
    for payload in payloads:
        req = Request("http://127.0.0.1:3100/api/leads", json.dumps(payload).encode("utf-8"),
                      {"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
        try:
            with build_opener(NoRedirect()).open(req, timeout=15) as result:
                print("Imported:", json.load(result)["id"])
        except HTTPError as error:
            if error.code == 409:
                print("Duplicate, review in Lead Desk:", payload["company_name"])
            else:
                raise SystemExit(f"Lead Desk import failed (HTTP {error.code}).") from None


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    reader = commands.add_parser("scan")
    reader.add_argument("output", type=Path)
    reader.add_argument("channels", nargs="+")
    reader.add_argument("--limit", type=int, choices=range(1, 101), default=40, metavar="1–100")
    importer = commands.add_parser("import")
    importer.add_argument("cards", type=Path)
    importer.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.command == "scan":
        if len(args.channels) > 5 or any(not re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{3,31}", x) for x in args.channels):
            parser.error("Provide up to five public channel usernames.")
        if args.output.exists():
            parser.error("Specify a new output file.")
        asyncio.run(scan(args.channels, args.output, args.limit))
    else:
        import_cards(args.cards, args.apply)


if __name__ == "__main__":
    main()

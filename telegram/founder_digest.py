"""Send matching public project notices only to the two verified Rehy founders."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import sqlite3
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from telethon import TelegramClient, errors, functions, types, utils

from deepseek_discovery import active_pilot
from project_review import reply_draft, review
from prospect_outreach import run as run_outreach
from store_invitations import QUEUE as STORE_QUEUE, recheck as recheck_store


ROOT = Path(__file__).resolve().parent
MAX_AGE = timedelta(hours=48)
RECIPIENTS = ("@RE_HY", "@vany_terabyte")
SOURCES = ("@zakaz_design", "@GetClient", "@zerocode_jobs", "@freelance7", "@easy_wrk", "@expertiblog",
           "@getjob_it", "@program_job", "@aivacancychannel")
GROUP_SOURCES = ("digital_partners_chat", "slavelancers", "profiwork", "rueventjob4at",
                 "getfrilans", "proffreelancee_chat", "tilda_zakazy_chat")
BUSY_GROUP_SEARCH = ("лендинг", "сайт", "бота", "чат-бот", "mini app", "n8n", "автоматизация")
EXTRA_GROUPS_FILE = ROOT / "extra-telegram-groups.json"
EXTRA_GROUPS_PER_PASS = 8
FAST_SOURCES = ("@profiwork", "@slavelancers", "@getfrilans")
FILTER_VERSION = 8
INTENT = re.compile(r"\b(?:ищ(?:у|ем|ут)|нуж(?:ен|на|но|ны)|требуется|кто\s+(?:может|сможет))\b|(?:задача|проект):\s*", re.I)
ACTION = re.compile(r"(?:созда|сдела|разработ|настро|подключ|запусти|доработ|автоматизир|переработ|внедр)", re.I)
CLOSED = re.compile(r"(?:исполнитель|подрядчик|фрилансер|специалист)\s+(?:уже\s+)?(?:найден|выбран)|"
                    r"(?:нашли|выбрали|выбран|найден)\s+(?:уже\s+)?(?:исполнител|подрядчик|специалист)|"
                    r"(?:проект|заказ|вакансия|набор|поиск)\s+закрыт|(?:уже\s+)?не\s*актуальн|"
                    r"(?:виконавця|фрилансера)\s+знайдено|(?:про[еє]кт|замовлення)\s+закрит|при[её]м\s+(?:заявок|откликов)\s+(?:закрыт|заверш[её]н)", re.I)
BLOCK = re.compile(r"работа в штат|полная занятость|тип работы:\s*постоянная|"
                   r"накрут|спам|массов\w* рассылк|обход\w* блокиров|профессиональн\w* волонт|^\s*резюме", re.I)
OTHER_TITLE = re.compile(r"контент[- ]редактор|сценарист|менеджер по реклам|[sсc][mм][mм]|копирайтер|видеомонтаж[её]р|"
                         r"ассистент|продюсер|3d[_ -]визуализатор|графическ\w* дизайнер|seo|продвижен|creative|презентаци|"
                         r"контент.менеджер|подрядчик на трафик|вакансия по направлению:\s*контекст|^#помогу", re.I)
UNRELATED = re.compile(r"дизайн\s+(?:графическ|карточ|для компьютерного)|графическ\w* дизайн|отзыв|крауд|ссылочн|"
                          r"записать видео|снять видео|видеопрезентаци|видеоклип|сео|seo|копи[- ]?паст|"
                          r"доработка crm|штат|fullstack[- ]разработчик", re.I)
CONTACT_LABEL = re.compile(r"^(?:контакт[ы]?|связаться с (?:автором|заказчиком)|откликнуться|написать|личные сообщения)$", re.I)
TELEGRAM_ROUTE = re.compile(r"https://t\.me/([A-Za-z][A-Za-z0-9_]{3,31})/?", re.I)
CONTACT_LINE = re.compile(r"(?:контакт(?:ы|ное лицо)?(?:\s+для\s+связи)?\s*:|(?:связь|для связи|telegram|телеграм)\s*:|"
                          r"(?:^|\n)[ \t]*📝[ \t]*|(?:для отклика|отклик(?:нуться)?|писать|напишите|напиши|пишите|присылайте|автор)\b)"
                          r"[^\n]{0,90}?(?:\n[ \t]*)?((?<![\w.%+-])@[A-Za-z][A-Za-z0-9_]{3,31}|(?:https://)?t\.me/[A-Za-z][A-Za-z0-9_]{3,31})(?![\w/?#])", re.I)
MARKET_HOST = re.compile(r"(?<![\w.])(?:kwork\.(?:ru|com)|fl\.ru|freelance\.(?:ru|ua|tg)|freelancehunt\.com|workspace\.ru|weblancer\.net|freelance\.habr\.com|hh\.ru|influencersoffuture\.ru|(?:[\w-]+\.)*obsion\.ru)(?![\w.])", re.I)
OFFER = re.compile(r"ищ[уе]м?\s+(?:заказчик|клиент|заказ|работу|проектн\w*\s+(?:задач|работ))|"
                   r"бер[уё]м?\s+(?:ваш\w+\s+)?(?:проект[ыаов]*|задачи)\s+в\s+работу|"
                   r"вы\s+находите\s+клиентов|привлечени\w+\s+(?:клиент|заказчик)|(?:#помогу|предлагаю\s+(?:свои\s+)?услуги)|"
                   r"свободн\w+\s+(?:ресурс|слот)|(?:я|мы)\s+специализиру\w+\s+на|чем\s+могу\s+помочь|"
                   r"что\s+прилетает\s+чаще\s+всего|разбираем\s+поток\s+задач|"
                   r"(?:ищу|ищем)\s+(?:в\s+команду\s+)?(?:qa|лидогенератор|тестировщик)|"
                   r"^(?:\S+\s+){0,4}(?:нужен|нужна|нужно)[^\n?]{0,70}\?", re.I)
DM = re.compile(r"(?:пишите|напишите|писать|присылайте|отправляйте|откликнитесь|за\s+(?:тз|подробностями))"
                r"[^\n.!?]{0,80}\b(?:л[сc]|л\s*/\s*с|личку|личные\s+сообщения)\b", re.I)
MENTION = re.compile(r"(?<![\w.%+-])@[A-Za-z][A-Za-z0-9_]{3,31}|(?:https?://)?t\.me/", re.I)
GATE = re.compile(r"(?:заполните|заполнить|заполняйте|отклик\s+через)[^\n.!?]{0,55}(?:форму|анкету|бота|площадку)|"
                  r"(?:получить|покажем|пришл[её]м)\s+(?:ссылку на заказ|контакт(?:ы)? заказчика)|"
                  r"(?:forms\.gle|forms\.yandex\.|docs\.google\.com/forms)", re.I)
WEB_REQUEST = re.compile(
    r"(?:ищ(?:у|ем)|нуж(?:ен|на|но|ны)|требуется|кто\s+(?:может|сможет))[^.!?\n]{0,95}"
    r"(?:\bсайт\w*|лендинг|интернет[ -]магазин|веб[ -](?:сайт|сервис|приложени))", re.I)
DIRECT_REQUEST = re.compile(r"\bнуж(?:ен|на|но|ны)\s+(?:(?:простой|новый|аккуратный|современный|"
                            r"одностраничный|адаптивный|продающий|telegram|телеграм|тг)[ -]+){0,3}"
                            r"(?:сайт|лендинг|(?:чат[ -]?)?бот|mini[ -]?app|мини[ -]?приложение|автоматизация)", re.I)
GROUPS = (
    ("mini", re.compile(r"mini[ -]?apps?|мини[ -]?(?:апп|приложени)|(?:telegram|телеграм).{0,14}web[ -]?app|web[ -]?app.{0,16}(?:telegram|телеграм)", re.I)),
    ("bot", re.compile(r"(?:телеграм|telegram|тг|м[аa][кx]с|max)[ -]?бот|бота?\s+(?:для|в)\s+(?:telegram|телеграм|тг|max|макс)|чат[ -]?бот|бота?\s+(?:и\s+настроить|на\s+salebot)", re.I)),
    ("web", re.compile(r"\b(?:лендинг|веб[ -]?(?:сайт|платформ|приложени)|сайт[а-я]*|интернет[ -]магазин)", re.I)),
    ("automation", re.compile(r"автоматиз\w*.{0,55}(?:заяв|оплат|мониторинг|уведомлен|документ|обращен|заказ|процесс)|"
                              r"(?:настро|созда|сдела|внедр)\w*.{0,50}\bn8n\b", re.I)),
)


def category(body):
    title = next((line for line in body.splitlines() if line.strip()), "")
    if CLOSED.search(body) or BLOCK.search(body) or OFFER.search(body[:600]) or OTHER_TITLE.search(title) or UNRELATED.search(title):
        return None
    if not INTENT.search(body) or not (ACTION.search(body) or DIRECT_REQUEST.search(body)):
        return None
    # A technology mentioned in the description may be incidental (SEO, video, hiring).
    for kind, pattern in GROUPS:
        if kind == "web":
            if pattern.search(title) or WEB_REQUEST.search(body[:440]):
                return kind
        elif pattern.search(body[:600]):
            return kind
    return None


def route_allowed(msg, body):
    buttons = [b for row in (msg.buttons or []) for b in row]
    urls = [b.url for b in buttons if b.url]
    urls.extend(entity.url for entity in msg.entities or [] if isinstance(entity, types.MessageEntityTextUrl))
    return not (CLOSED.search(body) or any(CLOSED.search(b.text) for b in buttons)
                or MARKET_HOST.search(body) or GATE.search(body)
                or any(MARKET_HOST.search(url) or GATE.search(url) for url in urls))


def get_route(msg, body):
    if not route_allowed(msg, body):
        return None
    candidates = set()
    for b in (b for row in (msg.buttons or []) for b in row):
        label = re.sub(r"^[^\w]+", "", b.text).strip(" .!…")
        if b.url and CONTACT_LABEL.fullmatch(label) and TELEGRAM_ROUTE.fullmatch(b.url):
            candidates.add(TELEGRAM_ROUTE.fullmatch(b.url).group(1).lower())
    for entity, label in msg.get_entities_text(types.MessageEntityTextUrl):
        label = re.sub(r"^[^\w]+", "", label).strip(" .!…")
        if CONTACT_LABEL.fullmatch(label) and TELEGRAM_ROUTE.fullmatch(entity.url):
            candidates.add(TELEGRAM_ROUTE.fullmatch(entity.url).group(1).lower())
    for contact in CONTACT_LINE.finditer(body):
        candidates.add(contact.group(1).rsplit("/", 1)[-1].lstrip("@").lower())
    if len(candidates) != 1:
        return None
    return "https://t.me/" + next(iter(candidates))


def is_group_source(source):
    return source.lstrip("@").casefold() in (*GROUP_SOURCES, *extra_group_sources())


def extra_group_sources():
    try:
        names = json.loads(EXTRA_GROUPS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    return tuple(dict.fromkeys(name.lower() for name in names
                              if re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{3,31}", name)
                              and not name.lower().startswith(("obsion", "kwork"))
                              and name.lower() not in GROUP_SOURCES))


async def candidate_route(msg, body, allow_author):
    route = get_route(msg, body)
    if route or not allow_author or msg.fwd_from or msg.buttons or msg.is_reply:
        return route
    if (not DM.search(body) or MENTION.search(body) or not route_allowed(msg, body)
            or any(isinstance(entity, (types.MessageEntityTextUrl, types.MessageEntityMentionName))
                   for entity in msg.entities or [])):
        return None
    author = await msg.get_sender()
    if isinstance(author, types.User) and author.username and not (author.bot or author.deleted):
        return f"https://t.me/{author.username.lower()}"
    return None


async def still_open(client, card, *, first_contact=False):
    if card.get("source_type") == "store_invitation":
        if not await asyncio.to_thread(recheck_store, card["invitation_proof"]):
            return False
        try:
            target = await client.get_entity("@" + urlparse(card["route"]).path.strip("/"))
        except (ValueError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
            return False
        return target if isinstance(target, types.User) and not (target.deleted or target.bot) else False
    source, post_id = urlparse(card["url"]).path.strip("/").split("/")
    try:
        peer = "@" + source
        group = is_group_source(source)
        if card.get("discovery") == "deepseek":
            pilot = active_pilot()
            if source.casefold() not in pilot.get("sources", {}):
                return False
            peer = await client.get_entity(peer)
            if (not isinstance(peer, types.Channel) or not peer.username
                    or str(peer.id) != card["key"].partition(":")[0]):
                return False
            group = bool(peer.megagroup)
        msg = await client.get_messages(peer, ids=int(post_id))
        if not msg or not msg.date or msg.date < datetime.now(timezone.utc) - MAX_AGE:
            return False
        body = (msg.raw_text or "").split("➖➖")[0]
        if not route_allowed(msg, msg.raw_text or ""):
            return False
        route = await candidate_route(msg, body, group)
        if route != card["route"] or category(body) != card["category"]:
            return False
        if review(body, card["category"]).rejection or clean_excerpt(body) != card["summary"]:
            return False
        target = await client.get_entity("@" + urlparse(route).path.strip("/"))
        if not isinstance(target, types.User) or target.deleted or target.bot:
            return False
        if first_contact and (not group or msg.fwd_from or msg.is_reply or msg.sender_id != target.id
                              or not (DM.search(body) or re.search(r"\bотклик\s+в\s+(?:лс|личк\w*)", body, re.I))):
            return False
        if group and msg.replies and msg.replies.replies:
            try:
                async for reply in client.iter_messages(peer, reply_to=msg.id, limit=20):
                    if reply.sender_id == msg.sender_id and CLOSED.search(reply.raw_text or ""):
                        return False
            except errors.RPCError as error:
                if type(error).__name__ in {"MsgIdInvalidError", "PeerIdInvalidError"}:
                    return False
                raise
        return target
    except (ValueError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError, errors.ChannelPrivateError):
        return False


def clean_excerpt(body):
    body = body.split("➖➖")[0]
    body = re.sub(r"https?://\S+|@[\w]+|[\w.+-]+@[\w.-]+\.[a-z]+|(?:\+?\d[\d ()-]{8,}\d)", "[см. пост]", body, flags=re.I)
    return " ".join(body.split())[:350].strip()




async def recent_messages(client, entity, cutoff, discovery=None, after_id=0, peer=None):
    peer = entity if peer is None else peer
    if after_id:
        async for message in client.iter_messages(peer, min_id=after_id, limit=160, reverse=True):
            yield message
        return
    busy_group = entity.username.casefold() == "profiwork"
    searches = (None, *BUSY_GROUP_SEARCH) if busy_group else (None,)
    seen = set()
    if discovery and discovery["posts"]:
        for message in await client.get_messages(peer, ids=discovery["posts"]):
            if message and message.date and message.date >= cutoff:
                seen.add(message.id)
                yield message
    for term in searches:
        limit = 60 if discovery else (30 if term else (180 if entity.megagroup else 60))
        async for message in client.iter_messages(peer, limit=limit, search=term):
            if message.date < cutoff:
                break
            if message.id not in seen:
                seen.add(message.id)
                yield message


def source_paused(db):
    pause = db.execute("SELECT until FROM source_pause LIMIT 1").fetchone()
    if pause and pause[0] > time.time():
        until = datetime.fromtimestamp(pause[0], ZoneInfo("Europe/Moscow"))
        print(f"Telegram read pause until {until:%d.%m %H:%M:%S} MSK. No source check.", flush=True)
        return True
    return False


async def resolve_source(client, db, source):
    key = source.casefold()
    cached = db.execute("SELECT peer_id, access_hash, username, is_group, is_channel FROM source_peer "
                        "WHERE name=? AND expires_at>?", (key, int(time.time()))).fetchone()
    if cached:
        peer_id, access_hash, username, group, channel = cached
        meta = SimpleNamespace(id=peer_id, username=username, megagroup=group, broadcast=channel)
        return meta, types.InputPeerChannel(peer_id, access_hash)
    entity = await client.get_entity(source)
    if not isinstance(entity, types.Channel) or not entity.username or entity.access_hash is None:
        return None, None
    with db:
        db.execute("INSERT OR REPLACE INTO source_peer VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (key, entity.id, entity.access_hash, entity.username, bool(entity.megagroup),
                    bool(entity.broadcast), int(time.time()) + 7 * 86400))
    return entity, types.InputPeerChannel(entity.id, entity.access_hash)


async def collect(client, db, all_groups=False):
    if source_paused(db):
        return False
    cutoff = datetime.now(timezone.utc) - MAX_AGE
    pilot = active_pilot()
    discovered = {
        "@" + name: pilot["sources"][name]
        for name in list(pilot.get("sources", {}))[-12:]
        if not name.startswith("obsion")
    }
    fixed = (*SOURCES, *("@" + name for name in (*GROUP_SOURCES, *extra_group_sources())))
    known = {name.casefold() for name in fixed}
    discovered = {source: data for source, data in discovered.items() if source.casefold() not in known}
    sources = (*fixed, *discovered)
    if not all_groups:
        rotation = tuple(source for source in sources if source not in FAST_SOURCES)
        slot = (int(time.time()) // 900) * EXTRA_GROUPS_PER_PASS % len(rotation)
        sources = (*FAST_SOURCES, *(rotation + rotation)[slot:slot + EXTRA_GROUPS_PER_PASS])
    rejected = Counter()
    for source in sources:
        try:
            await asyncio.sleep(.8)
            discovery = discovered.get(source)
            entity, peer = await resolve_source(client, db, source)
            if entity is None:
                continue
            if discovery and entity.username.casefold() != source[1:]:
                continue
            group = bool(entity.megagroup) if discovery else is_group_source(source)
            if (group and not entity.megagroup) or (not group and not entity.broadcast):
                continue
            scanned = selected = 0
            checkpoint = db.execute("SELECT last_id FROM source_cursor WHERE peer_id=?", (entity.id,)).fetchone()
            after_id = checkpoint[0] if checkpoint else 0
            latest = after_id
            async for msg in recent_messages(client, entity, cutoff, discovery, after_id, peer=peer):
                latest = max(latest, msg.id)
                if msg.date < cutoff:
                    continue
                scanned += 1
                body = (msg.raw_text or "").split("➖➖")[0]
                kind = category(body)
                if not kind:
                    continue
                evaluation = review(body, kind)
                if evaluation.rejection:
                    rejected[evaluation.rejection] += 1
                    continue
                route = await candidate_route(msg, body, group)
                if not route:
                    rejected["нет прямого контакта или отклик закрыт"] += 1
                    continue
                if discovery and (not route_allowed(msg, msg.raw_text or "") or len(body.strip()) < 90):
                    continue
                role = ("автор приглашает в личку, роль в проекте уточнить" if not get_route(msg, body)
                        else "контакт для отклика, роль в проекте уточнить")
                key = f"{entity.id}:{msg.id}"
                card = {"key": key, "category": kind,
                        "summary": clean_excerpt(body), "date": msg.date.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m %H:%M МСК"),
                        "role": role,
                        "grade": evaluation.grade,
                        "budget": evaluation.budget,
                        "deadline": evaluation.deadline,
                        "draft": reply_draft(kind, body),
                        "route": route, "filter_version": FILTER_VERSION,
                        "url": f"https://t.me/{entity.username}/{msg.id}",
                        "at": int(msg.date.timestamp())}
                if discovery:
                    card["discovery"] = "deepseek"
                signature = re.sub(r"[^\w]+", "", card["summary"].casefold())
                card["signature"] = hashlib.sha256(f"{route}:{signature}".encode()).hexdigest()
                save_card(db, card)
                selected += 1
            if latest > after_id:
                with db:
                    db.execute("INSERT INTO source_cursor VALUES (?, ?) ON CONFLICT(peer_id) DO UPDATE SET last_id=excluded.last_id",
                               (entity.id, latest))
            print(f"{source}: {scanned} fresh checked; {selected} before live status check", flush=True)
        except (ValueError, errors.ChannelPrivateError, errors.UsernameInvalidError,
                errors.UsernameNotOccupiedError, errors.ChannelInvalidError) as error:
            with db:
                db.execute("DELETE FROM source_peer WHERE name=?", (source.casefold(),))
            print(f"{source}: {type(error).__name__}", flush=True)
        except errors.FloodWaitError as error:
            with db:
                db.execute("INSERT INTO source_pause VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET until=excluded.until",
                           (int(time.time()) + error.seconds + 3,))
            print(f"Telegram requested a {error.seconds}s wait; ending scan.", flush=True)
            return False
    print(f"Review rejected: {dict(rejected)}", flush=True)
    return True


def save_card(db, card):
    priority = {"mini": 4, "bot": 3, "web": 2, "automation": 1}[card["category"]]
    priority += 10 if card["grade"] == "S" else 0
    with db:
        db.execute("INSERT INTO cards VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET body=excluded.body, priority=excluded.priority, stamp=excluded.stamp",
                   (card["key"], card["at"], priority, json.dumps(card, ensure_ascii=False)))


def load_store_invitations(db, freshness):
    try:
        rows = json.loads(STORE_QUEUE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    for row in rows:
        if row["verified_at"] < freshness:
            continue
        digest = hashlib.sha256(f"{row['url']}:{row['route']}".encode()).hexdigest()
        card = {"key": "store:" + digest, "at": row["verified_at"], "category": row["kind"],
                "summary": f"{row['shop']} — {row['summary']}", "url": row["url"], "route": row["route"],
                "grade": "A", "filter_version": FILTER_VERSION, "source_type": "store_invitation",
                "invitation_proof": row}
        save_card(db, card)


def is_repost(card, previously_sent):
    normalized = re.sub(r"\W+", " ", card["summary"].casefold()).strip()
    if len(normalized) < 70:
        return False
    for previous in previously_sent:
        if previous.get("route") != card["route"]:
            continue
        other = re.sub(r"\W+", " ", previous.get("summary", "").casefold()).strip()
        if SequenceMatcher(None, normalized, other, autojunk=False).ratio() >= .92:
            return True
    return False




async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--configure", action="store_true", help="Resolve the official founders and pin their account IDs.")
    parser.add_argument("--collect-only", action="store_true")
    parser.add_argument("--all-groups", action="store_true", help="Check all configured groups in this pass.")
    args = parser.parse_args()
    os.umask(0o077)
    db = sqlite3.connect(ROOT / "founder-digest.sqlite3")
    db.execute("CREATE TABLE IF NOT EXISTS source_pause(id INTEGER PRIMARY KEY, until INTEGER NOT NULL)")
    if not args.configure and source_paused(db):
        db.close()
        return
    client = TelegramClient(os.environ["SESSION_PATH"], int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"],
                            receive_updates=False, flood_sleep_threshold=0, connection_retries=5, timeout=5)
    client.session.save_entities = False
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise SystemExit("Telegram session is not authorized.")
        settings = ROOT / "founder-recipients.json"
        if args.configure:
            users = [await client.get_entity(name) for name in RECIPIENTS]
            if not all(isinstance(u, types.User) and not u.bot and u.username and u.username.casefold() == name[1:].casefold()
                       for name, u in zip(RECIPIENTS, users)) or len({u.id for u in users}) != len(RECIPIENTS):
                raise SystemExit("Recipient identity check failed.")
            with settings.open("x", encoding="utf-8") as file:
                json.dump({u.username.casefold(): u.id for u in users}, file)
            print("Verified Telegram recipients:", ", ".join(u.username for u in users), flush=True)
            return
        with db:
            db.executescript("CREATE TABLE IF NOT EXISTS cards(key TEXT PRIMARY KEY, stamp INTEGER, priority INTEGER, body TEXT);"
                             "CREATE TABLE IF NOT EXISTS delivered(recipient INTEGER, card_key TEXT, PRIMARY KEY(recipient, card_key));"
                             "CREATE TABLE IF NOT EXISTS source_cursor(peer_id INTEGER PRIMARY KEY, last_id INTEGER NOT NULL);"
                             "CREATE TABLE IF NOT EXISTS source_peer(name TEXT PRIMARY KEY, peer_id INTEGER NOT NULL,"
                             "access_hash INTEGER NOT NULL, username TEXT NOT NULL, is_group INTEGER NOT NULL,"
                             "is_channel INTEGER NOT NULL, expires_at INTEGER NOT NULL);"
                             "CREATE TABLE IF NOT EXISTS delivery_pause(until INTEGER NOT NULL);"
                             "CREATE TABLE IF NOT EXISTS delivery_clock(id INTEGER PRIMARY KEY, stamp REAL NOT NULL);")
        collected = await collect(client, db, all_groups=args.all_groups)
        if collected and not args.collect_only:
            pins = json.loads(settings.read_text(encoding="utf-8"))
            users = [await client.get_entity(name) for name in RECIPIENTS]
            if any(not isinstance(u, types.User) or u.bot or u.id != pins.get(name[1:].casefold())
                   for name, u in zip(RECIPIENTS, users)):
                raise SystemExit("Recipient account changed; delivery stopped.")
            freshness = int((datetime.now(timezone.utc) - MAX_AGE).timestamp())
            load_store_invitations(db, freshness)
            await run_outreach(client, db, users, still_open, is_repost, freshness, FILTER_VERSION)
        if collected:
            print("Research pass complete.", flush=True)
    finally:
        await client.disconnect()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())

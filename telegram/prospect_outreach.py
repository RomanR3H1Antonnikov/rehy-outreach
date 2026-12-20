"""First replies to authors who explicitly requested a Telegram DM."""

import asyncio
import hashlib
import json
import re
import time

from telethon import errors, functions, types, utils


FUNNEL = re.compile(r"obsion|обсион|\boption\b|(?:заказ|задача|кейс|отзыв)\s+(?:уже\s+)?(?:есть|опубликован)\s+(?:у нас|на сайте)|"
                    r"(?:перейдите|зайдите|откликнитесь)\s+(?:к нам\s+)?(?:на (?:сайт|платформу|биржу)|в бот)|"
                    r"платн\w*\s+(?:доступ|подписк)|[?&]start=|kwork\.ru|workspace\.ru", re.I)
NEGATIVE = re.compile(r"^\W*нет\b|не\s*актуальн|уже\s+(?:нашли|закрыли|решили)|исполнитель\s+найден|"
                      r"не\s+(?:нужно|интересует)|не пишите|удалите мой контакт", re.I)
POSITIVE = re.compile(r"^\W*(?:да|актуально)\s*[.!]?$|\b(?:да[,! ]+)?(?:ещ[её]\s+)?"
                      r"(?:актуально|ищ(?:у|ем)\s+исполнителя|давайте\s+обсудим|можем\s+обсудить|"
                      r"пришлите\s+(?:оценку|предложение|кейсы)|готов[аы]?\s+обсудить)\b", re.I)
STOP_ERRORS = {"FloodWaitError", "PeerFloodError", "UserRestrictedError", "FrozenMethodInvalidError"}
SAFE_REJECTIONS = {"UserPrivacyRestrictedError", "UserIsBlockedError", "YouBlockedUserError",
                   "PremiumAccountRequiredError", "AllowPaymentRequiredError"}
DAILY_MAX = 12
FIRST_CONTACT_GAP = 600
REPLY_WINDOW = 7 * 86400


def setup(db):
    with db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS prospect_contact (
                peer INTEGER PRIMARY KEY, access_hash INTEGER NOT NULL, card_key TEXT UNIQUE NOT NULL,
                started INTEGER NOT NULL, sent_id INTEGER, body TEXT NOT NULL, status TEXT NOT NULL,
                reply TEXT, message TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS prospect_checked (card_key TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS prospect_notice (
                peer INTEGER NOT NULL, recipient INTEGER NOT NULL, PRIMARY KEY(peer,recipient)
            );
            CREATE TABLE IF NOT EXISTS prospect_pause (id INTEGER PRIMARY KEY CHECK(id=1), until INTEGER NOT NULL);
        """)


def reply_status(messages):
    texts = []
    for msg in messages:
        body = (msg.raw_text or "").strip()
        urls = [e.url for e in msg.entities or [] if isinstance(e, types.MessageEntityTextUrl)]
        urls.extend(b.url for row in (msg.buttons or []) for b in row if b.url)
        if FUNNEL.search(" ".join((body, *urls))):
            return "redirect", None
        texts.append(body)
    if any(NEGATIVE.search(body) for body in texts):
        return "closed", None
    for body in texts:
        if POSITIVE.search(body) and "?" not in body.splitlines()[0]:
            return "interested", body[:500]
    return "waiting", None


def pause_until(db):
    rows = db.execute("SELECT until FROM delivery_pause UNION ALL SELECT until FROM prospect_pause").fetchall()
    return max((row[0] for row in rows), default=0)


def stop_on_limit(db, error):
    if type(error).__name__ not in STOP_ERRORS:
        return False
    until = int(time.time()) + error.seconds + 60 if isinstance(error, errors.FloodWaitError) else 253402300799
    with db:
        db.execute("INSERT OR REPLACE INTO prospect_pause VALUES(1,?)", (until,))
    print(f"Prospect outreach paused by Telegram: {type(error).__name__}", flush=True)
    return True


def send_id(response, random_id):
    if isinstance(response, types.UpdateShortSentMessage):
        return response.id
    return next((item.id for item in getattr(response, "updates", [])
                 if isinstance(item, types.UpdateMessageID) and item.random_id == random_id), None)


async def send(client, peer, message, seed):
    random_id = int.from_bytes(hashlib.blake2b(seed.encode(), digest_size=8).digest(), "big", signed=True)
    response = await client(functions.messages.SendMessageRequest(
        peer=peer, message=message, random_id=random_id, no_webpage=True,
    ))
    return send_id(response, random_id)


async def check_replies(client, db):
    for peer, access_hash, sent_id, started, first_message in db.execute(
        "SELECT peer,access_hash,sent_id,started,message FROM prospect_contact "
        "WHERE status='waiting' AND started>=?", (int(time.time()) - REPLY_WINDOW,)
    ).fetchall():
        target = types.InputPeerUser(peer, access_hash)
        try:
            recent = await client.get_messages(target, limit=20)
        except (errors.PeerIdInvalidError, errors.UserIdInvalidError):
            with db:
                db.execute("UPDATE prospect_contact SET status='unreachable' WHERE peer=?", (peer,))
            continue
        if sent_id is None:
            sent_id = next((msg.id for msg in recent if msg.out and msg.raw_text == first_message
                            and msg.date.timestamp() >= started - 2), None)
            if sent_id is None:
                continue
        incoming = [msg for msg in recent if not msg.out and msg.id > sent_id and msg.sender_id == peer]
        status, reply = reply_status(incoming)
        with db:
            db.execute("UPDATE prospect_contact SET sent_id=?,status=?,reply=? WHERE peer=?",
                       (sent_id, status, reply, peer))


async def notify_founders(client, db, users):
    for peer, raw, reply in db.execute(
        "SELECT peer,body,reply FROM prospect_contact WHERE status='interested' ORDER BY started"
    ).fetchall():
        card = json.loads(raw)
        message = ("Rehy · заказчик подтвердил актуальность\n\n"
                   f"Ответ: {reply}\n\nЗадача: {card['summary']}\n"
                   f"Контакт: {card['route']}\nИсточник: {card['url']}\n\n"
                   "Первый ответ получил аккаунт Rehy. Договоритесь, кто продолжит диалог.")
        for user in users:
            if db.execute("SELECT 1 FROM prospect_notice WHERE peer=? AND recipient=?", (peer, user.id)).fetchone():
                continue
            last = db.execute("SELECT stamp FROM delivery_clock WHERE id=1").fetchone()
            if last:
                await asyncio.sleep(max(0, last[0] + 30 - time.time()))
            with db:
                db.execute("INSERT OR REPLACE INTO delivery_clock VALUES(1,?)", (time.time(),))
            try:
                await send(client, utils.get_input_peer(user), message, f"outreach-handoff:{peer}:{user.id}")
            except errors.RandomIdDuplicateError:
                pass
            except errors.RPCError as error:
                if type(error).__name__ in SAFE_REJECTIONS:
                    print(f"Outreach handoff unavailable for one recipient: {type(error).__name__}", flush=True)
                    continue
                raise
            with db:
                db.execute("INSERT INTO prospect_notice VALUES (?,?)", (peer, user.id))
            print(f"Qualified Telegram lead delivered to {user.username}", flush=True)


async def contact_author(client, db, users, validator, is_repost, freshness, version):
    now = int(time.time())
    last, count = db.execute("SELECT MAX(started),COUNT(*) FROM prospect_contact WHERE started>=?",
                             (now - 86400,)).fetchone()
    if count >= DAILY_MAX or (last and now - last < FIRST_CONTACT_GAP):
        return
    recent = [json.loads(body) for (body,) in db.execute("SELECT body FROM prospect_contact WHERE started>=?",
                                                        (now - REPLY_WINDOW,))]
    candidates = db.execute(
        "SELECT key,body FROM cards WHERE stamp>=? AND json_extract(body,'$.filter_version')=? "
        "AND NOT EXISTS (SELECT 1 FROM prospect_checked WHERE card_key=cards.key) "
        "AND NOT EXISTS (SELECT 1 FROM prospect_contact WHERE card_key=cards.key) "
        "AND NOT EXISTS (SELECT 1 FROM delivered WHERE card_key=cards.key) "
        "ORDER BY priority DESC, stamp DESC LIMIT 24", (freshness, version),
    ).fetchall()
    for key, raw in candidates:
        card = json.loads(raw)
        author = None if is_repost(card, recent) else await validator(client, card, first_contact=True)
        if (not author or author.is_self or author.access_hash is None or author.id in {user.id for user in users}
                or db.execute("SELECT 1 FROM prospect_contact WHERE peer=?", (author.id,)).fetchone()
                or await client.get_messages(utils.get_input_peer(author), limit=1)):
            with db:
                db.execute("INSERT OR IGNORE INTO prospect_checked VALUES (?)", (key,))
            continue
        subject = {"mini": "Telegram Mini App", "bot": "бота", "web": "сайта", "automation": "автоматизации"}[card["category"]]
        message = f"Добрый день! Увидел ваше приглашение для подрядчиков по поводу {subject}. Подскажите, задача ещё актуальна?"
        with db:
            db.execute("INSERT INTO prospect_contact VALUES (?,?,?,?,?,?,?,?,?)",
                       (author.id, author.access_hash, key, now, None, raw, "waiting", None, message))
        try:
            msg_id = await send(client, utils.get_input_peer(author), message, f"outreach-first:{author.id}:{key}")
        except errors.RPCError as error:
            if type(error).__name__ in SAFE_REJECTIONS:
                with db:
                    db.execute("UPDATE prospect_contact SET status='unreachable' WHERE peer=?", (author.id,))
                return
            raise
        with db:
            db.execute("UPDATE prospect_contact SET sent_id=? WHERE peer=?", (msg_id, author.id))
        print(f"Telegram first contact sent for {key}", flush=True)
        return


async def run(client, db, users, validator, is_repost, freshness, version):
    setup(db)
    if pause_until(db) > time.time():
        print("Telegram outreach is paused.", flush=True)
        return
    try:
        await check_replies(client, db)
        await notify_founders(client, db, users)
        await contact_author(client, db, users, validator, is_repost, freshness, version)
    except errors.RPCError as error:
        if not stop_on_limit(db, error):
            raise

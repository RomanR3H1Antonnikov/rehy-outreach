"""Find current projects in Threads and track manually contacted prospects."""

import json
import pipeline
from collections import Counter
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from studio import ROOT, RemoteHTTPError, telegram, threads
from project_review import DELIVERABLES, reply_draft, review


PINS = Path("/opt/rehy-telegram-reader/founder-recipients.json")
QUERIES = (
    "сайт", "бот", "лендинг", "разработчик", "подрядчик",
    "автоматизация", "интеграция", "n8n", "тильда",
)
FRESHNESS = timedelta(hours=72)
FIELDS = "id,text,username,permalink,timestamp,is_quote_post,is_reply"
STOP = re.compile(r"(?:уже\s+)?(?:нашли\s+(?:подрядчика|исполнителя)|(?:исполнитель|подрядчик)\s+найден)|"
                  r"поиск закрыт|не актуально|ищу работу|помогу с разработкой", re.I)


def open_queue():
    db = sqlite3.connect(ROOT / "outreach.sqlite3")
    db.row_factory = sqlite3.Row
    with db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS candidate (
                post_id TEXT PRIMARY KEY, ref TEXT UNIQUE, author TEXT NOT NULL, url TEXT NOT NULL,
                posted INTEGER NOT NULL, brief TEXT NOT NULL, draft TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'new'
            );
            CREATE TABLE IF NOT EXISTS handoff (
                ref TEXT NOT NULL, recipient INTEGER NOT NULL, PRIMARY KEY(ref, recipient)
            );
        """)
    return db


def founders():
    return json.loads(PINS.read_text(encoding="utf-8"))


def classify(post, own, cutoff):
    author = post.get("username", "")
    body = post.get("text", "").strip()
    url = post.get("permalink", "")
    post_id = post.get("id", "")
    if not re.fullmatch(r"[a-zA-Z0-9._]{1,30}", author) or author.casefold() == own:
        return None
    if not re.fullmatch(r"[0-9]{8,30}", post_id) or not body or STOP.search(body):
        return None
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.netloc not in
            {"threads.net", "www.threads.net", "threads.com", "www.threads.com"}):
        return None
    try:
        posted = datetime.fromisoformat(post.get("timestamp", ""))
    except ValueError:
        return None
    if posted.tzinfo is None or posted < cutoff or post.get("is_quote_post") or post.get("is_reply"):
        return None
    for kind in ("mini", "bot", "web", "automation"):
        if DELIVERABLES[kind].search(body) and not review(body, kind).rejection:
            subject = {"mini": "Mini App", "bot": "ботом", "web": "сайтом", "automation": "автоматизацией"}[kind]
            question = reply_draft(kind, body).split(". ", 3)[-1]
            draft = f"Здравствуйте! Увидел в Threads ваш запрос по работе с {subject}. Это ещё актуально? Если да, {question[0].lower()}{question[1:]}"
            return (post_id, author.casefold(), url, int(posted.timestamp()), " ".join(body.split())[:400], draft)
    return None


def scan():
    cutoff = datetime.now(timezone.utc) - FRESHNESS
    own = threads("GET", "/me", {"fields": "username"})["username"].casefold()
    posts = {}
    with closing(open_queue()) as db:
        added = 0
        for query in QUERIES:
            response = threads("GET", "/keyword_search", {
                "q": query, "search_type": "RECENT", "fields": FIELDS, "limit": 40,
                "since": int(cutoff.timestamp()),
            })
            for post in response.get("data", []):
                posts[post["id"]] = post
        with db:
            history = Counter((p.get("username") or "").lower() for p in posts.values())
            def quality(p):
                return pipeline.priority(p.get("text") or "", history[(p.get("username") or "").lower()])
            for post in sorted(posts.values(),key=quality,reverse=True):
                if not pipeline.eligible(post.get("text") or ""):
                    continue
                fields = classify(post, own, cutoff)
                if not fields:
                    continue
                post_id, author, url, posted, brief, draft = fields
                duplicate = db.execute("SELECT 1 FROM candidate WHERE author=? AND "
                                       "(brief=? OR status IN ('sent','interested') OR (status='new' AND posted>=?))", (author, brief, int(cutoff.timestamp()))).fetchone()
                if not duplicate:
                    added += db.execute(
                        "INSERT OR IGNORE INTO candidate(post_id,ref,author,url,posted,brief,draft) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (post_id, "TH" + post_id[-8:], author, url, posted, brief, draft),
                    ).rowcount
        print(f"Threads @{own}: {len(posts)} unique posts, {added} new outreach candidates.", flush=True)


def format_candidate(row):
    return (f"{row['ref']} · @{row['author']}\n{row['brief']}\n{row['url']}\n"
            f"Перед отправкой проверьте сайт, историю и живые обсуждения с клиентами. Профиль: https://www.threads.com/@{row['author']}\n\nЛичка:\n{row['draft']}")


def command(text, caller):
    args = text.split()
    pins = founders()
    if caller not in pins.values():
        return ""
    with closing(open_queue()) as db:
        if args == ["/outreach"]:
            since = int((datetime.now(timezone.utc) - FRESHNESS).timestamp())
            rows = db.execute("SELECT * FROM candidate WHERE status='new' AND posted>=? "
                              "ORDER BY posted DESC", (since,)).fetchall()
            rows = sorted(rows,key=lambda row:pipeline.priority(row["brief"]),reverse=True)[:3]
            return ("Новых подходящих запросов в Threads пока нет." if not rows else
                    "\n\n".join(map(format_candidate, rows)) +
                    "\n\nОтправлено: /outreach_sent TH… · Заинтересован: /outreach_yes TH…")
        if len(args) != 2 or args[0] not in {"/outreach_sent", "/outreach_yes"}:
            return "Команды: /outreach, /outreach_sent TH…, /outreach_yes TH…"
        row = db.execute("SELECT * FROM candidate WHERE ref=?", (args[1].upper(),)).fetchone()
        if row is None:
            return "Карточка Threads не найдена."
        if args[0] == "/outreach_sent":
            with db:
                db.execute("UPDATE candidate SET status='sent' WHERE ref=? AND status='new'", (row["ref"],))
            return f"{row['ref']} отмечен. После положительного ответа: /outreach_yes {row['ref']}"
        with db:
            db.execute("UPDATE candidate SET status='interested' WHERE ref=?", (row["ref"],))
        failed = []
        for name, peer in pins.items():
            if db.execute("SELECT 1 FROM handoff WHERE ref=? AND recipient=?", (row["ref"], peer)).fetchone():
                continue
            try:
                telegram("sendMessage", {"chat_id": peer, "text": "Threads · подтвердил интерес\n\n" +
                                         format_candidate(row), "disable_web_page_preview": True})
            except RemoteHTTPError:
                failed.append("@" + name)
                continue
            with db:
                db.execute("INSERT INTO handoff VALUES (?, ?)", (row["ref"], peer))
        if failed:
            return f"{row['ref']} сохранён. Нет доставки в {', '.join(failed)}. После запуска бота повторите /outreach_yes {row['ref']}."
        return f"{row['ref']} передан Роману и Ивану."


if __name__ == "__main__":
    scan()

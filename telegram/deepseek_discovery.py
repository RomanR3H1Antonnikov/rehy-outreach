"""Discover public Telegram sources through DeepSeek Search."""

import argparse
import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
STATE = ROOT / "deepseek-discovery.json"
KEY = ROOT / ".deepseek-search-key"
SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
COMPLETIONS_URL = "https://api.deepseek.com/chat/completions"
MSK = ZoneInfo("Europe/Moscow")
SOURCE_NAME = re.compile(r"[a-z][a-z0-9_]{3,31}")
EXCLUDED = re.compile(
    r"^(?:obsion|kwork|flru|freelancehunt|workspace|karlancer|weblancer|upwork|fiverr|freelancer_com)|bot$"
)
QUERIES = (
    'Telegram чат "поиск подрядчиков" разработка сайтов ботов',
    'Telegram сообщество заказчиков подряд Tilda сайты заказы',
    'Telegram чат n8n ищу специалиста проекты автоматизации',
    'Telegram "ищу разработчика" "mini app" проект',
    'Telegram "нужно сделать" "телеграм-бот" бюджет',
    'Telegram "ищу подрядчика" сайт лендинг бюджет',
    'Telegram "нужно настроить" автоматизация n8n интеграции',
    'Telegram "ищу разработчика" "чат-бот" пишите',
)
DAILY_QUERY = (
    'Telegram "ищу разработчика" бот оплаты подписки',
    'Telegram "ищу подрядчика" каталог интернет-магазин',
    'Telegram "нужен бот" запись клиентов',
    'Telegram "нужно сделать" мини-приложение',
    'Telegram "ищу специалиста" "n8n" заявки',
    'Telegram "нужен лендинг" отклик',
    'Telegram "ищу подрядчика" автоматизация заказов',
)


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def active_pilot(now=None):
    state = load_state()
    now = datetime.now(timezone.utc) if now is None else now
    if state and (state.get("continuous") or now.timestamp() < state.get("expires_at", 0)):
        return state
    return {}


def save_state(state):
    temporary = STATE.with_suffix(".next")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(STATE)


def telegram_reference(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in {"t.me", "telegram.me"}:
        return None
    parts = parsed.path.strip("/").lower().split("/")
    if parts[0] == "s":
        parts = parts[1:]
    if not parts or len(parts) > 2:
        return None
    name = parts[0]
    if not SOURCE_NAME.fullmatch(name) or EXCLUDED.search(name):
        return None
    if len(parts) == 1:
        return name, None
    if re.fullmatch(r"[1-9][0-9]{0,9}", parts[1]) and int(parts[1]) <= 2147483647:
        return name, int(parts[1])
    return None


def search(key, query):
    request = Request(
        SEARCH_URL,
        data=json.dumps({"query": query, "count": 20, "need_content": False}).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    for attempt in range(2):
        try:
            with urlopen(request, timeout=14) as response:
                return json.load(response)["results"]
        except HTTPError as error:
            if attempt or error.code not in {408, 429, 500, 502, 503, 504}:
                raise
        except (URLError, TimeoutError):
            if attempt:
                raise
        time.sleep(3)


def generate_queries(key, today):
    request = Request(
        COMPLETIONS_URL,
        data=json.dumps({
            "model": "deepseek-flash",
            "thinking": {"type": "disabled"},
            "max_tokens": 150,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Верни JSON с ключом queries и четырьмя поисковыми фразами на русском, 25–70 символов каждая. Без URL и поисковых операторов. Используй слова покупателя, который ищет исполнителя прямо сейчас."},
                {"role": "user", "content": f"Сегодня {today}. Найди варианты запросов для Rehy: Telegram-боты с оплатой, Telegram Mini Apps для записи и каталогов, сайты под ключ, автоматизация заказов и уведомлений. Интересуют разовые проекты с прямым откликом, без вакансий и бирж."},
            ],
        }).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=16) as response:
            data = json.load(response)
        phrases = json.loads(data["choices"][0]["message"]["content"])["queries"]
        if not isinstance(phrases, list):
            return ()
        valid = tuple(dict.fromkeys(
            phrase.strip() for phrase in phrases
            if isinstance(phrase, str) and re.fullmatch(r'[\w "«».,!?()–-]{25,70}', phrase.strip())
        ))[:3]
        print(f"DeepSeek Flash: {len(valid)} query variants", flush=True)
        return valid
    except (URLError, TimeoutError, ValueError, TypeError, KeyError, IndexError) as error:
        print(f"Query generation unavailable ({type(error).__name__}); using fixed queries.", flush=True)
        return ()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", action="store_true", help="Enable ongoing discovery.")
    parser.add_argument("--refresh", action="store_true", help="Search again today with alternate queries.")
    args = parser.parse_args()
    os.umask(0o077)
    now = datetime.now(timezone.utc)
    today = now.astimezone(MSK).date()
    state = load_state()
    if args.start and not state.get("continuous"):
        state = state or {"started_on": today.isoformat(), "runs": [], "sources": {}}
        state.pop("expires_at", None)
        state["continuous"] = True
        save_state(state)
    if not active_pilot(now):
        print("DeepSeek discovery inactive.", flush=True)
        return
    todays_run = next((run for run in state["runs"] if run["date"] == today.isoformat()), None)
    if todays_run and not args.refresh:
        print("Discovery already completed today.", flush=True)
        return

    from founder_digest import GROUP_SOURCES, SOURCES, extra_group_sources

    known = {name.lstrip("@").lower() for name in (*SOURCES, *GROUP_SOURCES, *extra_group_sources())}
    day_index = len(state["runs"])
    key = KEY.read_text(encoding="utf-8").strip()
    scores = defaultdict(float)
    matches = defaultdict(set)
    successful = 0
    variants = generate_queries(key, today)
    daily = DAILY_QUERY[day_index % len(DAILY_QUERY)]
    queries = (*QUERIES, daily, *variants)
    if args.refresh:
        queries = (daily, *variants,
                   'Telegram "нужно разработать" "отклик" бот',
                   'Telegram "сделать сайт" "напишите" бюджет',
                   'Telegram "ищу разработчика" "автоматизация" проект')
    for index, phrase in enumerate(queries):
        since = today - timedelta(days=45 if index == 0 and not args.refresh else 14)
        query = f"{phrase} site:t.me lang:ru"
        if index >= 3 or args.refresh:
            query += f" after:{since}"
        try:
            results = search(key, query)
        except HTTPError as error:
            print(f"Search {index + 1} HTTP {error.code}", flush=True)
            if error.code in {401, 402, 403, 404}:
                break
            continue
        except (URLError, TimeoutError) as error:
            print(f"Search {index + 1} {type(error).__name__}", flush=True)
            continue
        successful += 1
        best = {}
        for item in results:
            reference = telegram_reference(item["url"])
            if not reference:
                continue
            name, post = reference
            if name in known:
                continue
            score = float(item["rerank_score"])
            best[name] = max(score, best.get(name, 0))
            if post:
                matches[name].add(post)
        for name, score in best.items():
            scores[name] += score
    if not successful:
        raise SystemExit("No successful DeepSeek Search requests.")

    sources = state["sources"]
    new_sources = [name for name in sorted(scores, key=lambda n: (-scores[n], n)) if name not in sources][:5]
    for name in new_sources:
        sources[name] = {"found_on": today.isoformat(), "posts": []}
    for name, source in sources.items():
        if matches[name]:
            source["posts"] = sorted(set(source["posts"]) | matches[name], reverse=True)[:5]
    if todays_run:
        todays_run["requests"] += successful
        todays_run["new_sources"].extend(new_sources)
    else:
        state["runs"].append({"date": today.isoformat(), "requests": successful, "new_sources": new_sources})
    save_state(state)
    print(f"DeepSeek searches: {successful}; new sources: {', '.join(new_sources) or 'none'}", flush=True)


if __name__ == "__main__":
    main()

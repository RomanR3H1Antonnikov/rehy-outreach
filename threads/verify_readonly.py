"""One-off credential checks. Prints no tokens or message bodies."""

import os

for line in open("/opt/threads-studio/secrets.env", encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        key, value = line.split("=", 1)
        os.environ[key] = value

import studio


def probe(name, callback):
    try:
        print(name, callback(), flush=True)
    except Exception as error:
        print(name, "ERROR", str(error)[:350], flush=True)


probe("notion_queue", lambda: studio.notion("GET", f"/data_sources/{studio.SOURCE_ID}").get("id"))
probe("notion_rows", lambda: len(studio.notion_pages({"property": "Статус", "select": {"equals": "Одобрено"}})))
probe("notion_context_chars", lambda: len(studio.studio_context()))
probe("threads_account", lambda: studio.threads("GET", "/me", {"fields": "id,username"}).get("username"))
probe("threads_search", lambda: len(studio.threads("GET", "/keyword_search", {"q": "автоматизация", "search_type": "TOP", "fields": "id,text,username,permalink,timestamp", "limit": 1}).get("data", [])))
try:
    owned = studio.threads("GET", "/me/threads", {"fields": "id,text,timestamp,permalink", "limit": 1}).get("data", [])
    print("threads_own_posts", len(owned), flush=True)
    if owned:
        post_id = owned[0]["id"]
        probe("threads_insights", lambda: len(studio.threads("GET", f"/{post_id}/insights", {"metric": "views,likes,replies,reposts,quotes"}).get("data", [])))
        probe("threads_replies", lambda: len(studio.threads("GET", f"/{post_id}/replies", {"fields": "id,text,username,timestamp", "limit": 1}).get("data", [])))
except Exception as error:
    print("threads_own_posts", "ERROR", str(error)[:350], flush=True)
probe("telegram_bot", lambda: studio.telegram("getMe", {}).get("result", {}).get("username"))
probe("telegram_webhook_set", lambda: bool(studio.telegram("getWebhookInfo", {}).get("result", {}).get("url")))
probe("telegram_chats", lambda: sorted({str(x.get("message", {}).get("chat", {}).get("id")) for x in studio.telegram("getUpdates", {"timeout": 0, "limit": 20}).get("result", []) if x.get("message", {}).get("chat")}))

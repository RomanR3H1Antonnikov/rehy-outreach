# Rehy Outreach

Код и конфигурация работающих процессов с `extra-server`. Снимок от 20 декабря 2026 года включает Telegram Outreach, поиск публичных приглашений магазинов через DeepSeek, поиск в Threads и передачу лидов Роману и Ивану.

| Процесс | Где работает | Расписание |
| --- | --- | --- |
| Telegram | `telegram/founder_digest.py` и `telegram/prospect_outreach.py` | Каждые 15 минут. Основные чаты на каждом проходе, остальные в ротации |
| Расширение источников Telegram | `telegram/deepseek_discovery.py` | 10:00 МСК ежедневно |
| Приглашения магазинов к участию в проектах | `telegram/store_invitations.py` | В 11:30 и 17:30 МСК ежедневно |
| Поиск запросов Threads | `threads/outreach.py` | Ежечасно, в :10 |
| Внутренний бот и связанный учёт Threads | `threads/studio.py`, `threads/intake.py`, `threads/pipeline.py` | Служба менеджера и её расписание |

Telegram перепроверяет исходное приглашение и контакт, затем уточняет актуальность. Положительные ответы передаются двум закреплённым получателям. Предел составляет 12 первых сообщений за скользящие 24 часа, с интервалом от 10 минут. Между внутренними уведомлениями сохраняется пауза. При ограничениях Telegram работа откладывается на указанный платформой срок.

В Threads `/outreach` показывает очередь и черновики для ручной отправки в личку. `/outreach_sent TH…` отмечает отправку, `/outreach_yes TH…` передаёт подтверждённый интерес. `telegram/store_research.py` сохраняет прежний исследовательский режим. `telegram/lead_desk_pilot.py` поддерживает ручной импорт карточек с отметкой `approved`.

## Развёртывание

1. Скопируйте содержимое `telegram/` в `/opt/rehy-telegram-reader`, содержимое `threads/` в `/opt/threads-studio`, а юниты и drop-in из `systemd/` в `/etc/systemd/system`. При обновлении работающего хоста сохраните его локальные настройки и базы.
2. В каталоге Telegram запустите `python3 -m venv .venv` и `.venv/bin/python -m pip install -r requirements.txt`. На чистом хосте выполните `.venv/bin/python bootstrap_telegram.py --qr` из интерактивного SSH. Затем загрузите созданный `.env` в окружение и выполните `.venv/bin/python founder_digest.py --configure` для закрепления получателей.
3. Поместите ключ DeepSeek в `/opt/rehy-telegram-reader/.deepseek-search-key` и настройки Threads в `/opt/threads-studio/secrets.env`. Для файлов с секретами и Telegram-сессии установите режим `0600`. Шаблоны содержат имена параметров. Для связанных сценариев публикации могут потребоваться локальный `studio_context.md`, `reference_posts.json` или настройки Notion.
4. Выполните `systemctl daemon-reload`. Для проверки Telegram без отправки запустите `founder_digest.py --collect-only` с переменными из `.env`, пока плановый экземпляр выключен. Проверку поиска Threads можно запустить через `systemctl start rehy-threads-outreach.service`.
5. Включите нужные таймеры `rehy-founder-digest.timer`, `rehy-deepseek-discovery.timer`, `rehy-store-research.timer`, `rehy-threads-outreach.timer` и службу `threads-studio-manager.service`. `threads-studio.timer` относится к отдельному расписанию публикаций и аналитики.

Для переноса действующей установки отдельно защищённым способом перенесите её Telegram-сессию, идентификаторы закреплённых получателей, базы и локальные настройки. Они содержат ключи доступа или историю работы и в репозитории отсутствуют. Перенос базы Telegram сохраняет дедупликацию и историю первых контактов.

## Проверка работы

- `systemctl list-timers --all` показывает расписание.
- `journalctl -u rehy-founder-digest.service -n 100 --no-pager` показывает чтение источников, ограничения, первые сообщения и передачу подтверждённых лидов.
- `journalctl -u rehy-store-research.service -u rehy-threads-outreach.service -n 100 --no-pager` показывает объём поиска и число прошедших фильтр карточек.
- [Сводка проверки 20 декабря](production-audit-2026-12-20.md).

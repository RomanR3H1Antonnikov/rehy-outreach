"""Verify that a Telegram post requests a specific service, and describe the deal."""

import re
from dataclasses import dataclass


PROVIDER = re.compile(
    r"разработаю|разработаем|создам|создадим|соберу|собер[её]м|настрою|настроим|"
    r"\bсделаю\b|\bсделаем\b|что (?:могу|можем) реализовать|"
    r"\b(?:пишу|разрабатываю|создаю|делаю|собираю)\s+(?:чат[ -]?бот|telegram[ -]?бот|бот|сайт|лендинг)|"
    r"занимаюсь\s+разработкой\s+(?:telegram|телеграм|бот|сайт|лендинг)|"
    r"\b(?:ботов?|сайтов?|лендингов?)\s+на заказ|"
    r"(?:вашего|вашему) бизнеса\?|ищ[уе]м? (?:заказы|заказчиков|клиентов)|"
    r"\bчто (?:я\s+)?делаю\s*:|\bчем могу помочь\s*:|#резюме|#помогу", re.I,
)
PARTNERSHIP = re.compile(
    r"(?:работа|работать|сотрудничество|оплата|вознаграждение)\s+(?:только\s+)?(?:за|на)\s+(?:долю|процент)|"
    r"(?:ищу|ищем)\s+(?:техническ\w+\s+)?(?:соосновател\w*|партн[её]р\w*)|"
    r"(?:%|процент\w*|доля)\s+от\s+(?:выручки|прибыли|дохода|продаж|оборота)|"
    r"rev[ -]?share|revenue share|дол[яю]\s+в\s+проекте|без\s+(?:фиксированной\s+)?оплаты", re.I,
)
HIRING = re.compile(
    r"(?:на|для)\s+(?:долгосрочно\w*|постоянно\w*)\s+сотрудничеств|"
    r"в\s+(?:штат|пул)\b|полная занятость|full[ -]?time|официальное трудоустройство|"
    r"\bграфик\s+\d\s*/\s*\d|\b(?:оклад|зарплата)\b|пришлите\s+резюме|"
    r"занятость\s*:\s*полн|оформление\s*:\s*тк|\bandroid[-\s]+(?:developer|разработчик)|"
    r"администрировани\w*\s+(?:vpn|инфраструктур)|(?:поиск|набор)\s+исполнителей\s+на\s+будущее", re.I,
)
BUYER = re.compile(
    r"\b(?:ищ(?:у|ем)|нуж(?:ен|на|но|ны)|требуется|(?:в\s+)?поисках)\b|"
    r"#ищу|\bкто\s+(?:может|сможет|сделает|возьм[её]тся)|\b(?:задача|заказ|проект):", re.I,
)
BUILD = re.compile(r"сдела|созда|разработ|настро|подключ|запусти|доработ|автоматизир|переработ|внедр|собра|собер|сверста|перенес|перенос", re.I)
DELIVERABLES = {
    "mini": re.compile(r"mini[ -]?apps?|мини[ -]?(?:апп|приложени)|web[ -]?app", re.I),
    "bot": re.compile(r"\b(?:чат[ -]?бот|(?:телеграм|telegram|тг|max)[ -]?бот|бота?\b)", re.I),
    "web": re.compile(r"\b(?:сайт\w*|лендинг\w*|интернет[ -]магазин\w*|веб[ -]?(?:платформ|приложени|сервис))", re.I),
    "automation": re.compile(r"автоматиз|n8n|интеграци", re.I),
}
BUDGET = re.compile(
    r"\b(?:бюджет|оплата|стоимость)\s*(?:[:—–-]\s*)?((?:(?:от|до|около)\s+)?"
    r"\d[\d .,]*(?:\s*[-–—]\s*\d[\d .,]*)?\s*(?:₽|руб\w*|тыс\w*|к\b|k\b|\$|€|USD|EUR))", re.I,
)
DEADLINE = re.compile(r"\b(?:срок(?:и)?|дедлайн)\s*[:—–-]?\s*(до\s+[^\n.!?;]{2,36}|\d+\s*(?:дн\w*|недел\w*|месяц\w*))", re.I)
SCOPE = re.compile(r"референс|(?:готов\w*|есть)\s+(?:тз|макет|материал|контент)|структур|запис[ьи]|"
                   r"каталог|напоминани|подписк|интеграци|оплат|заявк|плат[её]ж|уведомлен|доставк|"
                   r"личн\w+ кабинет|функционал|наполнени|сценари|при[её]м|одностранич|визитк|"
                   r"webhook|\bapi\b", re.I)
DESIGN_ONLY = re.compile(r"графическ|веб[ -]?дизайнер|дизайнер\w*\s+(?:на|для|сдела\w*)\s+сайт|"
                         r"сделать\s+только\s+дизайн|(?:адаптивн\w*|интерактивн\w*)\s+прототип|"
                         r"прототип\s+(?:плюс|\+|и)\s+визуал|(?:макет|прототип)\s+в\s+figma", re.I)
WEB_BUILD = re.compile(r"сверста|собра\w+\s+сайт|запус\w*\s+сайт|под ключ|реализова\w* на\s+tilda|разработ\w+\s+сайт", re.I)
VISUAL_ASSETS = re.compile(r"\bcanva\b|шаблон\w*\s+(?:обложек|постов|сторис)|(?:обложк|карточк)\w*\s+для\s+(?:постов|соцсетей)|"
                           r"размер\w*\s+\d{3,4}\s*(?:на|[xх×])\s*\d{3,4}", re.I)
WEB_DELIVERY = re.compile(r"(?:сдела|созда|разработ|собра|собер|сверста|доработ|запус)\w*\s+(?:\w+\s+){0,2}"
                          r"(?:сайт|лендинг|интернет[- ]магазин)|\bнуж(?:ен|на)\s+(?:\w+\s+){0,2}(?:сайт|лендинг)", re.I)
CRYPTO_PAYMENT = re.compile(r"(?:оплат\w*|расч[её]т\w*)[\s:—–-]{1,8}(?:только\s+)?(?:в\s+|через\s+)?(?:крипт\w*|usdt|usdc|btc|ton)\b", re.I)
FIAT_OPTION = re.compile(r"(?:или|можно|возможн\w*)\s+(?:оплат\w*\s+)?(?:в\s+)?(?:рубл\w*|фиат\w*|по\s+безналу|на\s+сч[её]т)", re.I)


@dataclass(frozen=True)
class Review:
    rejection: str = ""
    grade: str = ""
    budget: str = ""
    deadline: str = ""
    design_only: bool = False


def review(body, kind):
    if PROVIDER.search(body):
        return Review(rejection="реклама или предложение услуг")
    if PARTNERSHIP.search(body):
        return Review(rejection="партнёрство или оплата от выручки")
    if HIRING.search(body):
        return Review(rejection="найм, пул или администрирование")
    if CRYPTO_PAYMENT.search(body) and not FIAT_OPTION.search(body):
        return Review(rejection="указана только оплата криптовалютой")
    if kind == "web" and not WEB_DELIVERY.search(body):
        return Review(rejection="разработка сайта не является предметом заказа")
    if kind == "web" and VISUAL_ASSETS.search(body) and not WEB_BUILD.search(body):
        return Review(rejection="запрошены материалы для соцсетей")
    deliverable = DELIVERABLES[kind]
    specific = any(
        BUYER.search(clause) and deliverable.search(clause)
        and (BUILD.search(clause) or re.search(r"\bнуж(?:ен|на|но|ны)\b", clause, re.I))
        for clause in re.split(r"[!?;]+|(?<=\.)\s+|\n+", body[:950])
    )
    budget = BUDGET.search(body)
    design = kind == "web" and bool(DESIGN_ONLY.search(body)) and not WEB_BUILD.search(body)
    if design:
        return Review(rejection="запрошен дизайн или прототип без реализации", design_only=True)
    if not specific:
        return Review(rejection="нет конкретного запроса на разработку")
    if not SCOPE.search(body) and not budget:
        return Review(rejection="нужно уточнить объём работ")
    deadline = DEADLINE.search(body)
    return Review(
        grade="S" if budget and not design else "A",
        budget=budget[1].strip() if budget else "",
        deadline=deadline[1].strip() if deadline else "",
        design_only=design,
    )


def reply_draft(kind, body, design_only=False):
    focus = {
        "mini": ("Telegram Mini App", "Какие действия пользователь должен уметь выполнить в первой версии?"),
        "bot": ("бота", "Какие действия бот должен выполнять в первой версии?"),
        "web": ("сайт", "Какие страницы и функции должны войти в первый запуск?"),
        "automation": ("автоматизацию", "Какие сервисы участвуют в процессе и что сейчас приходится делать вручную?"),
    }
    product, question = focus[kind]
    if design_only:
        product = "дизайн сайта"
        question = "Сколько страниц нужно спроектировать и есть ли примеры по стилю?"
    elif re.search(r"референс|готов\w* макет", body, re.I):
        question = "Можете прислать референс и показать, что должно работать в первой версии?"
    elif kind in {"bot", "mini"} and re.search(r"запис[ьи]|расписани", body, re.I):
        question = "Где сейчас ведёте расписание, с которым нужно связать запись?"
    return f"Здравствуйте! Я из Rehy Solutions. Увидел ваш запрос и могу обсудить {product}. {question}"

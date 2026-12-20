import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import timedelta
from experiment import plan, START

RULE = ('Цель — подтверждённые оплаты и квалификация при малых затратах времени. '
        'Не масштабируй по просмотрам, ответам или обещаниям. Не обещай аудит без материалов. '
        'До проверки только типовой ориентир, без персонального ТЗ, договора и реквизитов.')
HELP = """Пример /lead A03 TH-direct unverified lang=ru suspect=1 min=5 cycles=2 reminder=0
Вместо TH-direct укажите код опубликованного поста, если он известен. Значения накопительные. Без имён и файлов.
new → unverified → verified material=sample business=1 → qualified need=1 interest=1 authority=1 → proposal → won agreed=1 rub=25000 payment=R001
Каждая команда начинается с /lead ID КОД ЭТАП. material=sample|screen|url|request|process только после проверки. business=1 подтверждён бизнес, talk=1 состоялись переговоры, geo=RU только если подтверждено. payment — уникальная внутренняя метка фактически полученной оплаты. dormant при отсутствии материалов, lost при отказе. /leads /source TH-1216 /report"""

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS lead_state(ref TEXT PRIMARY KEY, data TEXT NOT NULL, payment TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS lead_log(ref TEXT,stage TEXT,at TEXT,data TEXT);
    CREATE TABLE IF NOT EXISTS attribution(code TEXT PRIMARY KEY,page_id TEXT UNIQUE,category TEXT,topic TEXT,cta TEXT);
    """)

def register(db,day,slot,group,topic,cta,code):
    db.execute("INSERT OR IGNORE INTO attribution VALUES(?,?,?,?,?)",(code,f'{day}:{slot}',group,topic,cta))

def prepare(db,day):
    for slot,body,group,topic,cta,code in plan(day):
        db.execute("INSERT OR IGNORE INTO drafts(day,slot,body,pillar) VALUES(?,?,?,?)",(day.isoformat(),slot,body,group))
        if db.execute("SELECT body FROM drafts WHERE day=? AND slot=?",(day.isoformat(),slot)).fetchone()[0]!=body:
            if db.execute("SELECT 1 FROM publications WHERE page_id=? AND stage='published'",(f'{day}:{slot}',)).fetchone():
                continue
            raise ValueError("Unexpected draft conflict")
        register(db,day,slot,group,topic,cta,code)

def migrate(db):
    for key,body in db.execute("SELECT page_id,body FROM publications WHERE stage='published'"):
        match=re.search(r'text=(TH-\d{4}[A-E]?)\b',body)
        if match:
            code=match[1]
            register(db,*key.split(':'),'архив','остатки' if code=='TH-1216' else 'магазин',
                     'пара карточек' if code=='TH-1216' else 'старый CTA',code)
    for n in range(14):
        day=START+timedelta(days=n)
        if db.execute("SELECT 1 FROM publications WHERE page_id like ?",(str(day)+':%',)).fetchone():
            raise ValueError('Day already started')
        db.execute("DELETE FROM drafts WHERE day=? AND page_id IS NULL",(str(day),))
        prepare(db,day)

def guidance(stage,a):
    if stage in ('lost','won'): return 'Закрыто.'
    if stage=='dormant':return 'Ждать материалов. Не напоминать.'
    if not a.get('material'):
        if a.get('cycles',0)>=3 or a.get('min',0)>=10 or a.get('reminder',0):
            return 'Стоп. Ждать материалов. Без новых уточнений и напоминаний.'
        return f"Только пример без личных данных. Осталось до {10-a.get('min',0)} мин, {3-a.get('cycles',0)} уточн., одно напоминание. Без ТЗ и реквизитов."
    if stage=='verified':return 'Уточнить бизнес, задачу, интерес и полномочия.'
    if stage=='qualified':return 'Подготовить предложение.'
    return 'Реквизиты допустимы после согласования.' if not a.get('agreed') else 'Проверить поступление денег.'

def leads(db):
    for ref,source,stage,data in db.execute("SELECT ref,source,stage,data FROM sales_leads LEFT JOIN lead_state USING(ref) ORDER BY updated_at DESC"):
        yield ref,source,stage,json.loads(data or '{}')

def command(db,msg,now):
    if msg=='/leads':
        return '\n'.join(f"{r} {c} {s} {'⚑' if a.get('suspect') else ''} {guidance(s,a)}" for r,c,s,a in leads(db)) or HELP
    parts=msg.split()
    if len(parts)<4:return HELP
    _,ref,code,stage,*args=parts
    ref=ref.upper()
    if not re.fullmatch('[A-Z0-9_-]{1,24}',ref) or stage not in 'new unverified verified qualified proposal won dormant lost'.split():return HELP
    row=db.execute("SELECT source,stage,data FROM sales_leads LEFT JOIN lead_state USING(ref) WHERE ref=?",(ref,)).fetchone()
    old=row[1] if row else None
    if row and row[0]!='TH-direct':
        if code not in (row[0],'TH-direct'):return 'Источник уже закреплён.'
        code=row[0]
    if code!='TH-direct' and not db.execute("SELECT 1 FROM attribution JOIN publications USING(page_id) WHERE stage='published' AND code=?",(code,)).fetchone():
        return 'Нет опубликованного кода. Проверьте /source или укажите TH-direct.'
    a=json.loads(row[2] if row and row[2] else '{}')
    if old=='won':return 'Оплата уже учтена.'
    patterns=dict(lang='[a-z]{2}',geo='[A-Z]{2}',material='sample|screen|url|request|process',
                  min='[0-9]{1,5}',cycles='[0-9]{1,3}',rub='[1-9][0-9]{0,8}',payment='[A-Za-z0-9_-]{2,30}')
    for k in 'suspect business need interest authority talk reminder agreed'.split():patterns[k]='[01]'
    for arg in args:
        k,_,v=arg.partition('=')
        if k not in patterns or not re.fullmatch(patterns[k],v):return HELP
        if k in ('rub','payment') and stage!='won':return 'Оплата только на этапе won.'
        if k in ('min','cycles','reminder') and int(v)<a.get(k,0):return 'Введите накопительные значения.'
        if k=='payment':v=v.upper()
        a[k]=int(v) if v.isdigit() and k!='payment' else v
    if old=='dormant' and stage in ('new','unverified'):return 'Ждать проверяемых материалов.'
    if stage in ('new','unverified','dormant') and a.get('material'):return 'Материалы уже отмечены.'
    if stage in ('verified','qualified','proposal','won') and not a.get('material'):return 'Сначала проверьте реальные материалы.'
    if stage in ('qualified','proposal','won') and not all(a.get(k) for k in ('business','need','interest','authority')):
        return 'Нужны business=1 need=1 interest=1 authority=1.'
    if stage=='proposal' and old not in ('qualified','proposal'):return 'Сначала qualified.'
    if stage=='won' and (old!='proposal' or not all(a.get(k) for k in ('rub','payment','agreed'))):
        return 'Нужны proposal, согласованный заказ и подтверждение оплаты с суммой и уникальной меткой.'
    if a.get('agreed') and stage not in ('proposal','won','lost'):return 'Сначала предложение.'
    if a.get('qualified') and stage not in ('qualified','proposal','won','lost'):
        return 'После квалификации укажите предложение или отказ.'
    if stage in ('qualified','proposal','won'):a['qualified']=1
    if stage in ('proposal','won'):a['proposal']=1
    if not a.get('material') and stage in ('new','unverified') and (a.get('min',0)>=10 or a.get('cycles',0)>=3):
        stage='dormant'
    stamp=now.isoformat()
    raw=json.dumps(a)
    try:
        with db:
            db.execute("INSERT INTO lead_state VALUES(?,?,?) ON CONFLICT(ref) DO UPDATE SET data=excluded.data,payment=excluded.payment",(ref,raw,a.get('payment')))
            db.execute("INSERT INTO sales_leads VALUES(?,?,?,?) ON CONFLICT(ref) DO UPDATE SET source=excluded.source,stage=excluded.stage,updated_at=excluded.updated_at",(ref,code,stage,stamp))
            db.execute("INSERT INTO lead_log VALUES(?,?,?,?)",(ref,stage,stamp,raw))
    except sqlite3.IntegrityError:return 'Метка оплаты занята.'
    return f'{ref} {code} {stage}. '+guidance(stage,a)

def stats(rows):
    t=Counter()
    for r,c,s,a in rows:
        t['total']+=1
        for k in ('material','suspect','business','qualified','proposal','talk'):t[k]+=bool(a.get(k))
        t['missing']+=not a.get('material')
        if s=='won' and a.get('payment') and a.get('rub') and a.get('qualified'):
            t['won']+=1
            t['rub']+=a['rub']
        if 'min' in a:t['tracked']+=1
        t['minutes']+=a.get('min',0)
    return t

def rate(t,v):
    return f"{1000*t['qualified']/v:.2f} / {1000*t['won']/v:.2f}" if v else '—'

def report(db,code=None):
    rows=list(leads(db))
    by=defaultdict(list)
    for row in rows:by[row[1]].append(row)
    posts=db.execute("""SELECT code,category,topic,cta,p.body,m.views FROM attribution JOIN publications p USING(page_id)
        LEFT JOIN first_day_metrics m ON p.post_id=m.post_id AND m.age_hours BETWEEN 24 AND 25
        WHERE stage='published' ORDER BY p.published_at DESC""").fetchall()
    if code:
        for c,g,topic,cta,body,v in posts:
            if c==code:
                t=stats(by[c])
                return (f"{c} · {g} · {topic} · {cta}\n{body}\nПросмотры за сутки {v if v is not None else '—'}\n"
                        f"Входящие {t['total']} → материалы {t['material']} → квалификация {t['qualified']} → КП {t['proposal']} → оплаты {t['won']} · {t['rub']} ₽. Флаг {t['suspect']}.")
        return 'Код не найден среди публикаций.'
    t=stats(rows)
    cost=f"{t['minutes']/t['qualified']:.1f}" if t['qualified'] and t['tracked']==len(rows) else 'н/д'
    lines=['Threads · обращения и сделки за всё время',
           f"Входящие {len(rows)}, без материалов {t['missing']}, флаг автоматизации {t['suspect']}. Без кода {len(by['TH-direct'])}.",
           f"С материалами {t['material']}, бизнес подтверждён {t['business']}, переговоры {t['talk']}.",
           f"Квалификация {t['qualified']} → КП {t['proposal']} → оплаты {t['won']} · {t['rub']} ₽.",
           f"Все минуты / квалиф. лид {cost}. Время внесено по {t['tracked']}/{len(rows)}.",
           '17–30 декабря · квалификации / оплаты на 1000 просмотров за первые сутки. Учитываются сделки по замеренным постам на дату отчёта.']
    groups=defaultdict(list)
    for c,g,topic,cta,body,v in posts:
        if g not in ('кейс','задача','оффер','тест'):continue
        groups[g].append((c,v))
    for g in ('кейс','задача','оффер','тест'):
        measured=[(c,v) for c,v in groups[g] if v is not None]
        views=sum(v for c,v in measured)
        u=stats([r for c,v in measured for r in by[c]])
        lines.append(f"{g} · замеры {len(measured)}/{len(groups[g])}, просмотры {views}, {rate(u,views)} · {u['rub']} ₽")
    for c,g,topic,cta,body,v in [p for p in posts if by[p[0]]][:12]:
        u=stats(by[c])
        lines.append(f"{c} {topic}/{cta} без материалов {u['missing']}/{u['total']}, квалиф. {u['qualified']}, оплат {u['won']}, {u['rub']} ₽")
    total=sum(map(len,groups.values()))
    done=sum(1 for batch in groups.values() for _,v in batch if v is not None)
    lines.append(f'Эксперимент · вышло {total}/70, замеров {done}.')
    if not t['won']:lines.append('Оплат нет. Победитель не выбран.')
    lines.append('Не масштабируем по диалогам. /source КОД · /leads · /cta')
    return '\n'.join(lines)

def breakdown(db):
    by=defaultdict(list)
    for row in leads(db):by[row[1]].append(row)
    data=defaultdict(list)
    for code,cta,v in db.execute("""SELECT code,cta,m.views FROM attribution JOIN publications p USING(page_id)
        LEFT JOIN first_day_metrics m ON p.post_id=m.post_id AND m.age_hours BETWEEN 24 AND 25
        WHERE stage='published' AND category IN ('кейс','задача','оффер','тест')"""):
        data[cta].append((code,v))
    lines=['CTA · 17–30 декабря · все обращения с кодом. Ставки по замеренным постам.']
    for cta,batch in data.items():
        t=stats([r for c,v in batch for r in by[c]])
        measured=stats([r for c,v in batch if v is not None for r in by[c]])
        v=sum(v or 0 for c,v in batch)
        lines.append(f"{cta} · постов {len(batch)}, без материалов {t['missing']}/{t['total']}, флаги {t['suspect']}, квалиф. {t['qualified']}, оплаты {t['won']}, {t['rub']} ₽. На 1000 просмотров К/О {rate(measured,v)}")
    return '\n'.join(lines)

def signals(body):
    return sum(bit for bit,pattern in [
        (1,r'наш[аиу]? |у меня |владел|прода[её]м|мой |веду |управляю'),
        (2,r'магазин|производ|клиент|салон|склад|бизнес|заказ|студи|сервис|товар'),
        (4,r'вручную|теря|ошиб|дубл|не успев|расхожд|ищу|нужен|нужна|проблем|не работает'),
        (8,r'https?://|t\.me/|\.ru\b|\.com\b'),
        (16,r'покупател|поставщик|отзыв|обсужда|доставк|возврат')
        ] if re.search(pattern,body,re.I))

def eligible(body):
    m=signals(body)
    return (m & 7)==7 and not re.search('подпишись|взаимн|пиши в лс|предлагаю услуги|накрутк',body,re.I)

def priority(body,history=0):
    m=signals(body)
    return 10*eligible(body)+3*bool(m&8)+2*bool(m&16)+min(3,history)

def allow_reply(db,kind,target,day):
    name=(target.get('username') or '').lower()
    if not name or db.execute("SELECT 1 FROM interactions WHERE lower(author)=? AND stage='published' AND day>=?",(name,str(day-timedelta(days=7)))).fetchone():return False
    if kind=='incoming':return True
    return eligible(target['text']) and priority(target['text'],db.execute("SELECT count(distinct text) FROM discoveries WHERE lower(author)=?",(name,)).fetchone()[0])>=12

def feedback(db):
    # Only paid outcomes may inform future topics. Never send lead details to the writer.
    counts=Counter()
    for ref,code,stage,a in leads(db):
        if stage=='won' and a.get('qualified') and a.get('payment') and a.get('rub') and not a.get('suspect'):
            row=db.execute("SELECT topic FROM attribution JOIN publications USING(page_id) WHERE stage='published' AND code=?",(code,)).fetchone()
            if row:counts[row[0]]+=1
    repeat=[k for k,v in counts.items() if v>=2]
    return RULE + (' Проверить ещё раз темы с повторными оплатами без обещаний результатов: '+', '.join(repeat) if repeat else ' Повторных подтверждённых оплат по теме недостаточно. Сохраняй разнообразие.')

def watch(db,day):
    if not START<=day<=START+timedelta(days=21):
        return ''
    expected=5*min(14,(day-START).days+1)
    published,missed=db.execute("""SELECT count(*),coalesce(sum(CASE WHEN substr(a.page_id,1,10)<? AND m.views IS NULL THEN 1 ELSE 0 END),0)
        FROM attribution a JOIN publications p USING(page_id)
        LEFT JOIN first_day_metrics m ON p.post_id=m.post_id AND m.age_hours BETWEEN 24 AND 25
        WHERE category IN ('кейс','задача','оффер','тест') AND stage='published'""",(str(day),)).fetchone()
    lines=[]
    if published<expected:lines.append(f'Проверить публикации · по графику {expected}, вышло {published}.')
    if missed:lines.append(f'Без суточного замера {missed} постов прошлых дней. Они исключены из ставок.')
    cohort={r[0] for r in db.execute("SELECT code FROM attribution WHERE category IN ('кейс','задача','оффер','тест')")}
    t=stats([r for r in leads(db) if r[1] in cohort])
    if t['total']>=2 and not t['material']:
        lines.append('По кодам есть обращения, но нет проверенных материалов. Проверьте текст просьбы и доступность обезличенного примера.')
    elif t['material'] and not t['qualified']:
        lines.append('Получены материалы. Проверьте бизнес и кто решает вопрос о заказе.')
    elif t['qualified'] and not t['won']:
        lines.append('Есть квалификация без оплат. Проверьте согласование объёма, цены и причины отказов.')
    elif published>=15 and not t['total']:
        lines.append('Нет обращений с кодом. Проверьте /inbox и переход в Telegram.')
    return '\n'.join(lines)


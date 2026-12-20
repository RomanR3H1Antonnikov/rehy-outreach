"""Telegram inbox. Only published Threads payloads can create attributed leads."""
import re
import secrets
import time
import sqlite3

BOT='https://t.me/rehythreadsxbot?start='
def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS tg_contacts(peer INTEGER PRIMARY KEY, code TEXT NOT NULL, ref TEXT UNIQUE, started INTEGER);
    CREATE TABLE IF NOT EXISTS tg_entry(peer INTEGER,code TEXT,stamp INTEGER,PRIMARY KEY(peer,code));
    CREATE TABLE IF NOT EXISTS tg_inbox(peer INTEGER,mid INTEGER,ref TEXT,stamp INTEGER,kind TEXT,
      header INTEGER DEFAULT 0, delivered INTEGER DEFAULT 0,tries INTEGER DEFAULT 0,retry INTEGER DEFAULT 0,
      PRIMARY KEY(peer,mid));
    CREATE INDEX IF NOT EXISTS tg_pending ON tg_inbox(delivered,retry);
    """)

def lookup(db,code):
    return db.execute("""SELECT a.topic,a.cta FROM attribution a JOIN publications p USING(page_id)
        WHERE a.code=? AND p.stage='published'""",(code,)).fetchone()

def receive(db,msg,now):
    chat=msg.get('chat',{})
    sender=msg.get('from',{})
    peer=chat.get('id')
    if chat.get('type')!='private' or not peer or sender.get('id')!=peer or sender.get('is_bot'):return
    text=(msg.get('text') or msg.get('caption') or '').strip()
    mid=msg['message_id']
    stamp=int(msg.get('date') or now.timestamp())
    if db.execute('SELECT 1 FROM tg_inbox WHERE peer=? AND mid=?',(peer,mid)).fetchone():return
    row=db.execute('SELECT code,ref,started FROM tg_contacts WHERE peer=?',(peer,)).fetchone()
    start=re.fullmatch(r'/start(?:@rehythreadsxbot)?(?:\s+(\S+))?',text,re.I)
    if start:
        code=(start[1] or '').upper()
        meta=lookup(db,code)
        if not meta:
            if row:
                code=row[0]
                meta=lookup(db,code)
            elif not code:
                return 'Если вы из Threads, отправьте код TH-… из публикации и коротко опишите задачу. Сообщение будет передано основателю Rehy Solutions.'
            else:return 'Код не найден. Откройте ссылку из публикации заново или укажите в сообщении, что вы из Threads.'
        if row and row[2]==mid:return
        if row and row[1]:code=row[0]
        with db:
            if meta:
                db.execute("INSERT OR IGNORE INTO tg_entry VALUES(?,?,?)",(peer,start[1].upper() if start[1] and lookup(db,start[1].upper()) else code,stamp))
            db.execute("""INSERT INTO tg_contacts VALUES(?,?,NULL,?) ON CONFLICT(peer)
                DO UPDATE SET code=excluded.code,started=excluded.started""",(peer,code,mid))
        ask={'таблица':'Пришлите по несколько обезличенных строк из двух таблиц.',
             'сайт':'Пришлите ссылку на ваш сайт и укажите проблемный шаг.',
             'бот':'Опишите текущий процесс и приложите обезличенный пример заявки.',
             'процесс':'Покажите на одном примере, что делаете вручную и какой результат нужен.'}
        return ('Здравствуйте! Это Rehy Solutions. Я передам ваше сообщение Роману. '+
                ask.get(meta[1] if meta else '', 'Опишите задачу и приложите обезличенный пример.')+
                ' Не отправляйте пароли, реквизиты и персональные данные.')
    if text.startswith('/'):return
    if msg.get('forward_origin') and not row:return
    code=row[0] if row else None
    ref=row[1] if row else None
    tag=re.search(r'(?<![\w-])TH-\d{4,6}(?:-\d|[A-E])?(?![\w-])',text,re.I)
    if tag and lookup(db,tag[0].upper()) and not ref:
        code=tag[0].upper()
    if not code and re.search(r'\b(?:из|с|from|do|de)\s+(?:threads|тредс[а-я]*|тредз[а-я]*)\b',text,re.I):
        code='TH-direct'
    if not code:return
    kind=next((k for k in ('photo','document','video','voice','audio','video_note') if msg.get(k)),None)
    if not kind and re.search(r'https?://\S+',text):kind='url'
    if not kind and (not text or not any(c.isalpha() or c.isdigit() for c in text)):return
    if not kind and tag and text==tag[0]:
        with db:
            db.execute("INSERT OR IGNORE INTO tg_contacts VALUES(?,?,NULL,?)",(peer,code,mid))
        return 'Код принят. Пришлите описание задачи и обезличенный пример для Романа.'
    kind=kind or 'text'
    fresh=not ref
    if fresh:ref='TG'+secrets.token_hex(5).upper()
    with db:
        if fresh:
            stage='unverified' if kind!='text' or len(text)>=32 else 'new'
            data='{}'
            when=now.fromtimestamp(stamp,now.tzinfo).isoformat()
            db.execute("INSERT INTO sales_leads VALUES(?,?,?,?)",(ref,code,stage,when))
            db.execute("INSERT INTO lead_state VALUES(?,?,NULL)",(ref,data))
            db.execute("INSERT INTO lead_log VALUES(?,?,?,?)",(ref,stage,when,data))
            db.execute("INSERT INTO tg_contacts VALUES(?,?,?,?) ON CONFLICT(peer) DO UPDATE SET code=excluded.code,ref=excluded.ref",(peer,code,ref,mid))
        elif kind!='text' or len(text)>=32:
            if db.execute("UPDATE sales_leads SET stage='unverified',updated_at=? WHERE ref=? AND stage='new'",(now.isoformat(),ref)).rowcount:
                db.execute("INSERT INTO lead_log SELECT ref,'unverified',?,data FROM lead_state WHERE ref=?",(now.isoformat(),ref))
        db.execute("INSERT INTO tg_inbox(peer,mid,ref,stamp,kind) VALUES(?,?,?,?,?)",(peer,mid,ref,stamp,kind))
    if fresh:return 'Обращение зарегистрировано для Романа. Дополнения можно прислать сюда же.'

def deliver(db,tg,owner):
    rows=db.execute("""SELECT i.peer,i.mid,i.ref,i.kind,i.header,i.tries,l.source FROM tg_inbox i
      JOIN sales_leads l USING(ref) WHERE delivered=0 AND retry<=? ORDER BY stamp,mid LIMIT 8""",(int(time.time()),)).fetchall()
    for peer,mid,ref,kind,header,tries,code in rows:
        try:
            if not header:
                label=' · вложение или ссылка, требуется проверка' if kind in ('photo','url','document','video') else ''
                card={'chat_id':owner,'text':f'Threads · {ref} · {code}{label}\nСообщение ниже'}
                try:
                    head=tg('sendMessage',{**card,'reply_markup':{'inline_keyboard':[[{'text':'Профиль отправителя','url':f'tg://user?id={peer}'}]]}})
                except Exception as exc:
                    if getattr(exc,'status',0)!=400:raise
                    head=tg('sendMessage',card)
                header=head['result']['message_id']
                with db:db.execute('UPDATE tg_inbox SET header=? WHERE peer=? AND mid=?',(header,peer,mid))
            result=tg('forwardMessage',{'chat_id':owner,'from_chat_id':peer,'message_id':mid})
            with db:db.execute("UPDATE tg_inbox SET delivered=? WHERE peer=? AND mid=?",(result['result']['message_id'],peer,mid))
        except Exception as e:
            wait=min(3600,60*2**min(tries,6))
            if getattr(e,'status',0)==400 and header:
                try:
                    result=tg('sendMessage',{'chat_id':owner,'text':f'{ref} · Telegram не разрешил переслать сообщение {mid}. Откройте профиль автора выше.'})
                    with db:db.execute("UPDATE tg_inbox SET delivered=-1 WHERE peer=? AND mid=?",(peer,mid))
                    continue
                except Exception:pass
            with db:db.execute('UPDATE tg_inbox SET tries=tries+1,retry=? WHERE peer=? AND mid=?',(int(time.time())+wait,peer,mid))
            break

def summary(db):
    starts=db.execute('SELECT count(distinct peer) FROM tg_entry').fetchone()[0]
    n,users,files,pending,failed=db.execute("""SELECT count(*),count(distinct peer),
        count(distinct case when kind in ('photo','url','document','video') then peer end),
        count(case when delivered=0 then 1 end),count(case when delivered=-1 then 1 end) FROM tg_inbox""").fetchone()
    return (f'Входящие бота · уникальных стартов по ссылке {starts}, обратились {users}, сообщений {n}. '
            f'Со ссылкой или вложением {files} (до проверки). В очереди {pending}, пересылка недоступна {failed}.')

def record_usage(root,day,result,model):
    usage=result.get('usage') or {}
    if not usage:return
    with sqlite3.connect(root/'threads-usage.sqlite3',timeout=2) as c:
        c.execute('CREATE TABLE IF NOT EXISTS usage(id TEXT PRIMARY KEY,day TEXT,model TEXT,prompt INTEGER,completion INTEGER,cached INTEGER)')
        c.execute('INSERT OR IGNORE INTO usage VALUES(?,?,?,?,?,?)',(result.get('id') or secrets.token_hex(10),day,model,
          usage.get('prompt_tokens',0),usage.get('completion_tokens',0),usage.get('prompt_cache_hit_tokens',0)))

def usage_report(root,day):
    path=root/'threads-usage.sqlite3'
    if not path.exists():return 'За сегодня пока нет замеров API.'
    with sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True) as c:
        data=c.execute('SELECT model,count(*),sum(prompt),sum(completion),sum(cached) FROM usage WHERE day=? GROUP BY model',(day,)).fetchall()
    lines=[]
    for m,n,i,o,h in data:
        line=f'{m} · {day} · запросов {n}, токены вход {i} (кэш {h}), выход {o}.'
        if m=='deepseek-flash' and 0<=h<=i:
            # api-docs.deepseek.com/quick_start/pricing, 2026-12-17, USD per 1M.
            low=(h*.003+(i-h)*.15+o*.60)/1e6
            line+=f' Оценка по тарифам 17.12.26 от ${low:.6f} до ${low*2:.6f}.'
        lines.append(line)
    return '\n'.join(lines) or 'За сегодня пока нет замеров API.'

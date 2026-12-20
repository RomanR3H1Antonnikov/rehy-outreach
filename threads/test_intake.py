import unittest,tempfile
import sqlite3
from pathlib import Path
import studio as s
import intake as i
import pipeline as p

class Inbox(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.executescript("""
        CREATE TABLE sales_leads(ref TEXT PRIMARY KEY,source,stage,updated_at);
        CREATE TABLE publications(page_id TEXT PRIMARY KEY,stage,post_id,body,published_at);
        INSERT INTO publications VALUES('2026-12-17:2','published','123','post','2026-12-17');
        """)
        p.init(self.db)
        i.init(self.db)
        p.register(self.db,'2026-12-17',2,'оффер','таблица','таблица','TH-261217-2')
        self.start='/start TH-261217-2'
    def msg(self,mid,text,**extra):
        return i.receive(self.db,dict({'chat':{'type':'private','id':5},'from':{'id':5},'text':text,'message_id':mid},**extra),s.now())
    def test_isolation(self):
        for text in ['/lead A01 TH-direct won','/report','/start TH-261218-1','hi']:
            self.msg(1,text)
        self.msg(2,self.start,chat={'type':'group','id':5})
        self.msg(3,self.start,**{'from':{'id':5,'is_bot':True}})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM tg_contacts").fetchone()[0],0)
    def test_start(self):
        self.assertIn('строк',self.msg(1,self.start))
        self.msg(2,self.start)
        self.msg(3,'/pause')
        self.assertFalse(list(p.leads(self.db)))
        self.assertIn('стартов по ссылке 1',i.summary(self.db))
    def test_dedup(self):
        self.msg(1,self.start)
        self.msg(2,'привет')
        self.msg(2,'привет')
        self.msg(3,'',document={'file_id':'xxx'})
        self.msg(4,'оплатил 50000 ₽')
        leads=list(p.leads(self.db))
        self.assertEqual(len(leads),1)
        self.assertEqual(leads[0][1:3],('TH-261217-2','unverified'))
        self.assertEqual(p.stats(leads)['material'],0)
        self.assertEqual(p.stats(leads)['won'],0)
        self.assertIn('сообщений 3',i.summary(self.db))
    def test_direct(self):
        self.msg(1,'Я из Threads')
        self.assertEqual(list(p.leads(self.db))[0][1],'TH-direct')
    def test_deliver(self):
        self.msg(1,self.start)
        self.msg(2,'мой текст')
        calls=[]
        def tg(method,body):
            calls.append(method)
            self.assertEqual(body['chat_id'],'42')
            if method=='forwardMessage' and len(calls)==2:raise TimeoutError
            return {'result':{'message_id':987}}
        i.deliver(self.db,tg,'42')
        self.db.execute("UPDATE tg_inbox SET retry=0")
        i.deliver(self.db,tg,'42')
        i.deliver(self.db,tg,'42')
        self.assertEqual(calls,['sendMessage','forwardMessage','forwardMessage'])
        self.assertIn('очереди 0',i.summary(self.db))
    def test_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n in range(2):
                i.record_usage(Path(tmp),'day',{'id':'q','usage':{'prompt_tokens':200,'completion_tokens':30}},'model')
            self.assertIn('запросов 1',i.usage_report(Path(tmp),'day'))
    def test_estimate(self):
        with tempfile.TemporaryDirectory() as tmp:
            i.record_usage(Path(tmp),'day',{'usage':{'prompt_tokens':1000000,'prompt_cache_hit_tokens':1000000}},'deepseek-flash')
            self.assertIn('$0.003000',i.usage_report(Path(tmp),'day'))
    def test_route(self):
        for n in range(14):
            rows=p.plan(p.START+p.timedelta(days=n))
            links=[body for slot,body,g,t,c,code in rows if g=='оффер' and body.endswith(i.BOT+code)]
            self.assertEqual(len(links),{0:2,1:0}.get(n,1))
            if n==0:
                self.assertTrue(rows[4][1].endswith(i.BOT+'TH-261217-5'))
                self.assertEqual(rows[4][4],'бот')

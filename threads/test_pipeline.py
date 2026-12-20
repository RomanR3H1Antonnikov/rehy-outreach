import unittest
import sqlite3
from collections import Counter
import studio as s
import pipeline as p

class Funnel(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.executescript("""
        CREATE TABLE sales_leads(ref TEXT PRIMARY KEY,source,stage,updated_at);
        CREATE TABLE publications(page_id TEXT PRIMARY KEY,stage,post_id,body,published_at);
        CREATE TABLE first_day_metrics(post_id,age_hours,views);
        CREATE TABLE drafts(day,slot,body,pillar,page_id,PRIMARY KEY(day,slot));
        CREATE TABLE discoveries(text,author);
        CREATE TABLE interactions(author,stage,day);
        INSERT INTO publications VALUES('2026-12-16:2','published','123','?text=TH-1216','2026-12-16');
        """)
        p.init(self.db)
        p.migrate(self.db)

    def tearDown(self):
        self.db.close()

    def lead(self,args,ref='A'):
        return p.command(self.db,'/lead '+ref+' TH-1216 '+args,s.now())

    def test_calendar(self):
        rows=self.db.execute('select body,pillar from drafts').fetchall()
        self.assertEqual(len(set(x.split('\n')[0] for x,y in rows)),70)
        self.assertEqual(Counter(y for x,y in rows),{'кейс':28,'задача':21,'оффер':14,'тест':7})
        self.assertTrue(all(80<=len(x)<=500 for x,y in rows))
        self.assertTrue(all('обезличен' in x or 'ссылку' in x for x,y in rows if y=='оффер'))
        self.assertEqual(self.db.execute("select count(*) from attribution").fetchone()[0],71)

    def test_unverified(self):
        self.assertIn('dormant',self.lead('unverified suspect=1 cycles=3'))
        self.lead('won payment=R1 rub=3000')
        self.lead('qualified material=sample')
        self.assertIn('оплаты 0',p.report(self.db))
        self.assertEqual(list(p.leads(self.db))[0][2],'dormant')
        self.assertIn('Стоп',self.lead('unverified reminder=1', 'B'))
        self.assertIn('dormant',self.lead('new min=10','C'))
        self.assertIn('Нет опубликованного',p.command(self.db,'/lead D TH-261217-1 new',s.now()))

    def test_receipt(self):
        for ref in ('A','B'):
            self.lead('verified material=sample business=1',ref)
            self.lead('qualified need=1 interest=1 authority=1',ref)
            self.lead('proposal',ref)
            self.assertIn('Нужны',self.lead('won agreed=1',ref))
            self.lead('won agreed=1 rub=3000 payment=R1',ref)
        self.assertIn('оплаты 1 · 3000 ₽',p.report(self.db,'TH-1216'))
        self.assertIn('недостаточно',p.feedback(self.db))

    def test_denominator(self):
        self.db.execute("insert into publications values('2026-12-17:1','published','x','post','2026-12-17')")
        p.command(self.db,'/lead Q TH-261217-1 qualified business=1 material=url need=1 interest=1 authority=1',s.now())
        self.assertIn('замеры 0/1',p.report(self.db))
        self.db.execute("insert into first_day_metrics values('x',24.3,100)")
        self.assertIn('10.00 / 0.00',p.report(self.db))

    def test_conversation(self):
        t={'username':'X','text':'Наш магазин теряет заказы на доставке, нужен сайт'}
        self.assertTrue(p.allow_reply(self.db,'external',t,p.START))
        self.db.execute("insert into interactions values('x','published','2026-12-16')")
        self.assertFalse(p.allow_reply(self.db,'incoming',t,p.START))
        self.assertFalse(p.eligible('У меня есть сайт, подписывайтесь'))

    def test_watch(self):
        self.assertIn('по графику 5',p.watch(self.db,p.START))
        self.db.execute("insert into publications values('2026-12-17:1','published','x','post','2026-12-17')")
        self.assertIn('замера 1',p.watch(self.db,p.START+p.timedelta(days=1)))

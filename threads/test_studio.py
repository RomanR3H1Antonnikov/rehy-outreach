import os
import tempfile
import unittest
from unittest.mock import patch

import studio


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = studio.ROOT
        self.path = studio.DB_PATH
        studio.ROOT = studio.Path(self.tmp.name)
        studio.DB_PATH = studio.ROOT / "state.sqlite3"
        self.db = studio.db_open()

    def tearDown(self):
        self.db.close()
        studio.ROOT = self.root
        studio.DB_PATH = self.path
        self.tmp.cleanup()

    def test_poster_never_consumes_old_notion_queue(self):
        with patch.dict(os.environ, {"LIVE_ENABLED": "1"}), patch.object(studio, "notion") as notion:
            self.assertIn("Старую очередь не трогаю", studio.post(self.db))
            notion.assert_not_called()

    def test_uncertain_publication_blocks_later_post(self):
        self.db.execute("INSERT INTO publications(page_id,stage,body) VALUES('a','publishing','text')")
        self.db.commit()
        with patch.dict(os.environ, {"LIVE_ENABLED": "1"}):
            with self.assertRaisesRegex(RuntimeError, "reconcile manually"):
                studio.post(self.db)

    def test_poster_recovers_stale_creation_and_retries_only_container(self):
        day = studio.today()
        self.db.execute("INSERT INTO drafts(day,slot,body,pillar) VALUES(?,?,?,?)", (day, 1, "Текст", "Инсайты"))
        self.db.execute("INSERT INTO publications(page_id,stage,body) VALUES(?,?,?)", (day + ":1", "creating", "Текст"))
        self.db.commit()
        with patch.dict(os.environ, {"LIVE_ENABLED": "1", "NOTION_MODE": "sqlite"}), \
                patch.object(studio.time, "sleep"), patch.object(studio, "publish_container",
                    side_effect=[studio.RemoteHTTPError(500, "Meta error"), "container"]) as create, \
                patch.object(studio, "publish_creation", return_value="thread") as publish:
            self.assertIn("опубликован thread", studio.post(self.db))
        self.assertEqual(create.call_count, 2)
        publish.assert_called_once_with("container")

    def test_manager_pause_blocks_roles(self):
        studio.set_setting(self.db, "paused", "1")
        with patch.object(studio, "research") as research:
            self.assertEqual(studio.run_role(self.db, "research"), "Система на паузе.")
            research.assert_not_called()

    def test_duplicate_draft_prevented_on_same_day(self):
        for slot in range(1, 5):
            self.db.execute("INSERT INTO drafts(day,slot,body,pillar,page_id) VALUES(?,?,?,?,?)",
                            (studio.today(), slot, "text", "Инсайты", f"page{slot}"))
        self.db.commit()
        with patch.dict(os.environ, {"LIVE_ENABLED": "1"}), patch.object(studio, "llm_json") as llm:
            self.assertIn("уже есть", studio.write(self.db))
            llm.assert_not_called()

    def test_context_reader_skips_dividers_and_reads_table_rows(self):
        response = {"results": [
            {"id": "1", "type": "divider", "divider": {}, "has_children": False},
            {"id": "2", "type": "table_row", "table_row": {"cells": [[{"plain_text": "Service"}], [{"plain_text": "Website"}]]}, "has_children": False},
        ], "has_more": False}
        with patch.object(studio, "notion", return_value=response):
            self.assertEqual(studio.page_text("page", strict=False), "Service | Website")

    def test_sqlite_poster_uses_local_queue_without_notion(self):
        self.db.execute("INSERT INTO drafts(day,slot,body,pillar) VALUES(?,?,?,?)",
                        (studio.today(), 1, "A useful local post", "Инсайты"))
        self.db.commit()
        with patch.dict(os.environ, {"LIVE_ENABLED": "1", "NOTION_MODE": "sqlite", "MIN_POST_DATE": studio.today()}), \
                patch.object(studio, "threads", side_effect=[{"id": "container"}, {"id": "post"}]), \
                patch.object(studio, "notion") as notion:
            self.assertIn("опубликован post", studio.post(self.db))
            notion.assert_not_called()
        row = self.db.execute("SELECT stage,post_id FROM publications").fetchone()
        self.assertEqual((row["stage"], row["post_id"]), ("published", "post"))

    def test_sqlite_writer_does_not_repeat_existing_day(self):
        for slot in range(1, 5):
            self.db.execute("INSERT INTO drafts(day,slot,body,pillar) VALUES(?,?,?,?)",
                            (studio.today(), slot, f"Post {slot}", "Инсайты"))
        self.db.commit()
        with patch.dict(os.environ, {"LIVE_ENABLED": "1", "NOTION_MODE": "sqlite"}), \
                patch.object(studio, "llm_json") as llm:
            self.assertIn("уже есть", studio.write(self.db))
            llm.assert_not_called()

    def test_existing_bot_can_use_manager_handler(self):
        self.assertIn("паузе", studio.handle_manager_command(self.db, "/pause"))
        self.assertEqual(studio.setting(self.db, "paused"), "1")
        self.assertIn("возобновлена", studio.handle_manager_command(self.db, "/resume"))

    def test_writer_retries_invalid_lengths_before_queueing(self):
        invalid = {"posts": [{"text": "too short", "pillar": "Инсайты"}] * 4}
        valid = {"posts": [{"text": text, "pillar": "Инсайты"} for text in [
            "Перед запуском бота проверьте, где хранится история обращений и кто её видит. Это влияет на работу команды.",
            "Каталог в Mini App стоит сначала проверить на реальных вопросах покупателей. Так проще выбрать нужные поля.",
            "Отчёт по заявкам полезен, если владелец видит причину отказа и следующий шаг. Одного счётчика мало.",
            "Для нового сайта заранее запишите, кто обновляет карточки и сроки ответа клиенту. Это стоит решить до запуска.",
        ]]}
        reviews = {"reviews": [{"slot": i, "novelty": 1, "grounding": 1, "usefulness": 1}
                               for i in range(1, 5)]}
        with patch.dict(os.environ, {"LIVE_ENABLED": "1", "NOTION_MODE": "sqlite"}), \
                patch.object(studio, "studio_context", return_value="Студия делает ботов"), \
                patch.object(studio, "recent_posts", return_value=[]), \
                patch.object(studio, "llm_json", side_effect=[invalid, valid, reviews]) as llm:
            self.assertIn("4 поста готовы", studio.write(self.db))
            self.assertEqual(llm.call_count, 3)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0], 4)

    def test_missing_editor_review_keeps_candidate_out_of_queue(self):
        candidate = {"posts": [{"text": "Перед запуском бота проверьте, где хранится история обращений и кто её видит. Это влияет на работу команды.",
                                "pillar": "Инсайты"}]}
        with patch.dict(os.environ, {"LIVE_ENABLED": "1", "NOTION_MODE": "sqlite"}), \
                patch.object(studio, "studio_context", return_value=""), \
                patch.object(studio, "recent_posts", return_value=[]), \
                patch.object(studio, "llm_json", side_effect=[candidate, {"reviews": []}] * 5):
            with self.assertRaisesRegex(ValueError, "Writer failed"):
                studio.write(self.db)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0], 0)

    @patch.dict(os.environ, {"THREADS_TOKEN":"test"})
    def test_research_excludes_own_posts_and_marks_missing_external_evidence(self):
        self.db.execute("INSERT INTO discoveries(post_id,query,text,author,seen_at,rank) VALUES('old','ai','Own old post','rehy_automation',?,1)", (studio.now().isoformat(),))
        self.db.commit()
        own = {"id": "new", "text": "A substantial post from our own account, with enough text to qualify.", "username": "rehy_automation", "timestamp": studio.now().isoformat()}
        def fake_threads(method, path, params=None):
            return {"username": "rehy_automation"} if path == "/me" else {"data": [own]}
        with patch.object(studio, "threads", side_effect=fake_threads), patch.object(studio, "llm") as llm:
            self.assertIn("0 результатов", studio.research(self.db))
            llm.assert_not_called()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM discoveries").fetchone()[0], 0)
        self.assertIn("не подтверждены", studio.setting(self.db, "research_note"))

    def test_opening_similarity_rejects_repeated_reference_headline(self):
        self.assertGreaterEqual(studio.opening_similarity("Ночной звонок пропущен", "Ночной звонок пропущен"), 0.72)

    def test_analyst_sends_all_measured_posts_not_only_top_twenty(self):
        posts = [{"id": str(i), "text": f"Post {i}", "timestamp": studio.now().isoformat()} for i in range(25)]
        def fake_threads(method, path, params=None):
            if path == "/me/threads":
                return {"data": posts}
            return {"data": [{"name": "views", "total_value": {"value": int(path.strip("/").split("/")[0])}}]}
        with patch.object(studio, "threads", side_effect=fake_threads), \
                patch.object(studio, "notify") as notify:
            self.assertIn("25 постов", studio.analyze(self.db))
        self.assertIn("замерено 25 из 25", notify.call_args.args[0])
        self.assertIn("медиана 12", notify.call_args.args[0])

    def test_first_day_measurement_only_uses_due_published_posts(self):
        stamp = studio.now()
        for key, stage, age in [("due", "published", 24.5), ("old", "published", 30),
                                ("young", "published", 23), ("pending", "publishing", 24.5)]:
            self.db.execute("INSERT INTO publications(page_id,stage,post_id,body,published_at) VALUES(?,?,?,?,?)",
                            (key, stage, key, "Текст", (stamp - studio.timedelta(hours=age)).isoformat()))
        with patch.object(studio, "now", return_value=stamp), patch.object(
                studio, "threads", return_value={"data": [{"name": "views", "total_value": {"value": 42}}]}) as api:
            studio.collect_first_day(self.db)
            studio.collect_first_day(self.db)
        api.assert_called_once_with("GET", "/due/insights", {"metric": "views,replies"})
        self.assertEqual(tuple(self.db.execute("SELECT post_id,views FROM first_day_metrics").fetchone()), ("due", 42))


    def test_sales_pilot_prepares_five_real_posts_and_is_idempotent(self):
        stamp = studio.datetime(2026, 12, 14, 8, tzinfo=studio.TZ)
        studio.set_setting(self.db, "sales_pilot", "1")
        with patch.dict(os.environ, {"LIVE_ENABLED": "1", "NOTION_MODE": "sqlite"}), \
                patch.object(studio, "now", return_value=stamp), patch.object(studio, "llm") as llm:
            studio.write(self.db)
            studio.write(self.db)
        llm.assert_not_called()
        rows = self.db.execute("SELECT slot,body FROM drafts ORDER BY slot").fetchall()
        self.assertEqual([row["slot"] for row in rows], [1, 2, 3, 4, 5])
        self.assertIn("https://t.me/RE_HY?text=TH-1214", rows[1]["body"])
        self.assertTrue(all(len(row["body"]) <= 500 for row in rows))

    def test_lead_stage_update_preserves_first_source_and_deduplicates(self):
        self.db.execute("INSERT INTO publications(page_id,stage,body) VALUES('p','published','x')")
        self.db.execute("INSERT INTO attribution VALUES('TH-1214','p','x','x','x')")
        studio.handle_manager_command(self.db, "/lead A01 TH-1214 new")
        studio.handle_manager_command(self.db, "/lead a01 TH-direct won")
        self.assertEqual([tuple(row) for row in self.db.execute("SELECT ref,source,stage FROM sales_leads")],
                         [("A01", "TH-1214", "new")])

    def test_early_measurement_is_separate_and_only_runs_once(self):
        stamp = studio.now()
        published = (stamp - studio.timedelta(minutes=20)).isoformat()
        self.db.execute("INSERT INTO publications(page_id,stage,post_id,body,published_at) VALUES(?,?,?,?,?)",
                        ("page", "published", "thread", "Текст", published))
        with patch.object(studio, "now", return_value=stamp), patch.object(
                studio, "threads", return_value={"data": [{"name": "views", "total_value": {"value": 7}}]}) as api:
            self.assertEqual(studio.collect_early(self.db), 1)
            self.assertEqual(studio.collect_early(self.db), 0)
        api.assert_called_once_with("GET", "/thread/insights", {"metric": "views,replies"})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM first_day_metrics").fetchone()[0], 0)

if __name__ == "__main__":
    unittest.main()

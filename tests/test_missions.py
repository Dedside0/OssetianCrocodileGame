"""B1: persistent vocabulary, private records and isolated room decks."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from sqlalchemy import URL, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from missions import MissionStore
from missions.models import Category, Mission


class MissionStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = MissionStore("sqlite://")
        self.addCleanup(self.store.close)
        self.store.initialize()

    def test_public_topic_contract_has_only_ids_and_names(self):
        self.assertEqual(
            self.store.list_topics(),
            [{"id": "animals", "name": "Животные"},
             {"id": "objects", "name": "Предметы"}],
        )
        self.assertEqual(
            self.store.get_topic("animals"), self.store.list_topics()[0]
        )
        self.assertIsNone(self.store.get_topic("missing"))
        self.assertIsNone(self.store.get_mission(99999))

    def test_valid_seed_including_sources_variants_and_cyrillic_ae(self):
        animals = self.store.draw("BIRD", "animals", 99)
        objects = self.store.draw("BIRD", "objects", 99)
        records = animals + objects
        self.assertEqual((len(animals), len(objects)), (10, 10))
        for attr in ("title", "id", "word"):
            self.assertEqual(len({getattr(row, attr) for row in records}), 20)
        for row in records:
            self.assertIsInstance(row.id, int)
            self.assertEqual(self.store.get_mission(row.id), row)
            self.assertNotIn(row.word.casefold(), row.title.casefold())
            self.assertNotIn(
                row.translation_ru.casefold(), row.title.casefold()
            )
            self.assertIn(row.word, row.accepted_answers)
            self.assertTrue(row.teacher_description)
            self.assertIn(urlsplit(row.source_url).hostname,
                          {"ironau.ru", "www.ironau.ru"})
            self.assertIn(":~:text=", unquote(row.source_url))
        spellings = " ".join(r.word for r in records)
        self.assertIn("ӕ", spellings)
        self.assertNotIn("æ", spellings)
        table = next(r for r in objects if r.translation_ru == "стол")
        self.assertEqual(set(table.accepted_answers), {"фынг", "стъол"})

    def test_disk_database_retains_edits_and_custom_rows_on_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "words.sqlite3"
            url = URL.create("sqlite", database=str(path))
            first = MissionStore(url)
            try:
                first.initialize()
                original = first.draw("ABCD", "animals", 1)[0]
                with Session(first.engine) as db, db.begin():
                    db.get(Category, "animals").name = "Свои животные"
                    row = db.get(Mission, original.id)
                    row.teacher_description = "Примечание учителя"
                    row.title = "Нейтральное новое название"
                    db.add(Mission(
                        title="Дополнительная карточка", category_id="animals",
                        word="тест", translation_ru="тест",
                        accepted_answers=["тест"], source_url="",
                        teacher_description="Только тестовая запись",
                    ))
            finally:
                first.close()
            self.assertTrue(path.is_file())
            second = MissionStore(url)
            try:
                second.initialize()
                second.initialize()
                self.assertEqual(second.get_topic("animals")["name"],
                                 "Свои животные")
                saved = second.get_mission(original.id)
                self.assertEqual(
                    saved.teacher_description, "Примечание учителя"
                )
                self.assertEqual(saved.title, "Нейтральное новое название")
                with Session(second.engine) as db:
                    count = select(func.count()).select_from(Mission)
                    total = db.scalar(count)
                    custom = db.scalar(
                        select(Mission).where(Mission.seed_key.is_(None))
                    )
                self.assertEqual(total, 21)
                self.assertEqual(custom.word, "тест")
            finally:
                second.close()

    def test_duplicate_title_or_word_is_rejected(self):
        record = self.store.draw("ABCD", "animals", 1)[0]
        for title, word in [(record.title, "test"), ("Новая", record.word)]:
            with self.subTest(title=title), Session(self.store.engine) as db:
                db.add(Mission(
                    title=title, word=word, category_id="animals",
                    teacher_description="", translation_ru="",
                    accepted_answers=[word], source_url="",
                ))
                with self.assertRaises(IntegrityError):
                    db.commit()

    def test_draw_three_at_a_time_without_repeats_until_exhaustion(self):
        stream = []
        for _ in range(10):
            batch = self.store.draw("ABCD", "animals")
            self.assertEqual(len({row.id for row in batch}), 3)
            self.assertTrue(all(row.category_id == "animals" for row in batch))
            stream.extend(row.id for row in batch)
        cycles = [set(stream[start:start + 10]) for start in (0, 10, 20)]
        self.assertTrue(all(len(cycle) == 10 for cycle in cycles))
        self.assertEqual(cycles[0], cycles[1])
        self.assertEqual(cycles[1], cycles[2])

    def test_draw_uses_random_sample_not_database_order(self):
        # Make the choice deterministic only for the assertion.
        with patch.object(
            self.store._random, "sample",
            side_effect=lambda pool, k: pool[-k:][::-1],
        ) as sampler:
            first = self.store.draw("ABCD", "animals")
        sampler.assert_called_once()
        self.assertTrue(first[0].id > first[1].id > first[2].id)

    def test_histories_are_independent_and_room_cleanup_is_scoped(self):
        with patch.object(self.store._random, "sample",
                          side_effect=lambda pool, k: pool[:k]):
            animals = self.store.draw("AAAA", "animals")
            self.assertEqual(self.store.draw("BBBB", "animals"), animals)
            self.assertEqual(
                self.store.draw("AAAA", "objects"),
                self.store.draw("BBBB", "objects"),
            )
            second = self.store.draw("aaaa", "animals")
            first_ids = {r.id for r in animals}
            self.assertTrue(first_ids.isdisjoint(r.id for r in second))
            self.store.release_room("AAAA")
            self.assertEqual(self.store.draw("AAAA", "animals"), animals)
            self.assertEqual(self.store.draw("BBBB", "animals"), second)

    def test_concurrent_offers_in_one_room_consume_separate_words(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(self.store.draw, "ROOM", "animals")
                    for _ in range(3)]
        ids = [record.id for job in jobs for record in job.result()]
        self.assertEqual(len(set(ids)), 9)

    def test_empty_small_and_unknown_categories_and_invalid_count(self):
        with self.assertRaises(KeyError):
            self.store.draw("ROOM", "missing")
        for count in (0, -1, True):
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.store.draw("ROOM", "animals", count)
        with self.assertRaises(ValueError):
            self.store.draw("", "animals")
        with Session(self.store.engine) as db, db.begin():
            db.add(Category(id="custom", name="Учительская"))
        self.assertEqual(self.store.draw("ROOM", "custom"), [])
        with Session(self.store.engine) as db, db.begin():
            db.add(Mission(
                title="Тест № 1", category_id="custom", teacher_description="",
                word="test", translation_ru="", accepted_answers=["test"],
                source_url="",
            ))
        for _ in range(2):
            self.assertEqual(len(self.store.draw("ROOM", "custom")), 1)


if __name__ == "__main__":
    unittest.main()

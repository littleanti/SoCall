"""guest_store.py 단위 테스트 — 디스크 왕복·재시작 정규화·한도·만료·ID 형식 (LOG D26).

실행: .venv/Scripts/python.exe -m unittest discover -s backend/tests
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import guest_store  # noqa: E402
from guest_store import (  # noqa: E402
    STATE_ERROR, STATE_PREPARING, STATE_READY, ContactLimitError, GuestNotFound, GuestStore,
)


class GuestStoreTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="socall_guests_")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.store = GuestStore(self.root)

    def _contact(self, guest, name="엄마", idle_files=0, state=STATE_READY, **kw):
        c = self.store.new_contact(guest, name)
        for i in range(idle_files):
            with open(os.path.join(c.dir, f"idle_{i}.mp4"), "wb") as f:
                f.write(b"v")
        c.state = state
        for k, v in kw.items():
            setattr(c, k, v)
        self.store.save_contact(c)
        return c

    def test_guest_round_trip_and_id_validation(self):
        g = self.store.create_guest()
        self.assertRegex(g.id, r"^[0-9a-f]{32}$")
        fresh = GuestStore(self.root)                       # 재시작 = 새 저장소가 디스크에서 읽는다
        self.assertEqual(fresh.get_guest(g.id).created_at, g.created_at)
        for bad in ("", None, "../" + g.id[:29], g.id.upper(), g.id + "0", "f" * 32):
            with self.subTest(bad=bad):
                self.assertIsNone(fresh.get_guest(bad))

    def test_contact_persists_without_prompt_or_chat(self):
        g = self.store.create_guest()
        c = self._contact(g, idle_files=2, persona_done=True, persona_analyzed=True,
                          persona_fields={"speech_level": "반말"}, runtime_prompt="원문이 든 프롬프트 SECRET")
        with open(os.path.join(c.dir, "contact.json"), encoding="utf-8") as f:
            on_disk = json.load(f)
        self.assertNotIn("SECRET", json.dumps(on_disk, ensure_ascii=False))     # 메모리 프롬프트는 디스크에 없다
        self.assertNotIn("persona_fields", c.public())                         # 분석 필드는 응답에 없다
        loaded = GuestStore(self.root).get_contact(g.id, c.id)
        self.assertEqual(loaded.state, STATE_READY)
        self.assertEqual(loaded.idle_done, loaded.idle_total)
        self.assertIn("반말", loaded.prompt())                                 # 저장된 분석 필드로 프롬프트 재구성
        self.assertIn("엄마", loaded.prompt())

    def test_prompt_falls_back_to_name_only(self):
        g = self.store.create_guest()
        c = self.store.new_contact(g, "아빠", "막내")
        self.assertIn("아빠", c.prompt())
        self.assertIn("막내", c.prompt())
        c.runtime_prompt = "메모리"
        self.assertEqual(c.prompt(), "메모리")

    def test_restart_normalizes_interrupted_preparation(self):
        g = self.store.create_guest()
        done = self._contact(g, "준비끝", idle_files=2, state=STATE_PREPARING)
        half = self._contact(g, "반쯤", idle_files=guest_store.IDLE_VIDEO_COUNT - 1, state=STATE_PREPARING)
        lost = self._contact(g, "영상없음", idle_files=0, state=STATE_READY)
        fresh = GuestStore(self.root)
        self.assertEqual(fresh.get_contact(g.id, done.id).state, STATE_READY)
        for c in (half, lost):
            with self.subTest(name=c.name):
                got = fresh.get_contact(g.id, c.id)
                self.assertEqual(got.state, STATE_ERROR)
                self.assertTrue(got.persona_done)
                self.assertIn("다시", got.error)
        # 정규화 결과는 디스크에도 반영된다
        self.assertEqual(GuestStore(self.root).get_contact(g.id, half.id).state, STATE_ERROR)

    def test_idle_version_defaults_to_1_for_old_files_and_round_trips(self):
        """D31 이전 contact.json 에는 idle_version 이 없다 — 예전 방식(1)으로 읽고, 저장한 값은 다시 읽힌다."""
        g = self.store.create_guest()
        old = self._contact(g, "예전", idle_files=1)
        path = os.path.join(old.dir, "contact.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        del data["idle_version"], data["idle_migrate_failures"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        new = self._contact(g, "새", idle_files=1, idle_version=2, idle_migrate_failures=2)
        fresh = GuestStore(self.root)
        loaded_old = fresh.get_contact(g.id, old.id)
        self.assertEqual((loaded_old.idle_version, loaded_old.idle_migrate_failures), (1, 0))
        self.assertEqual(loaded_old.state, STATE_READY)          # 예전 영상으로 그대로 걸 수 있다
        loaded_new = fresh.get_contact(g.id, new.id)
        self.assertEqual((loaded_new.idle_version, loaded_new.idle_migrate_failures), (2, 2))
        for key in ("idle_version", "idle_migrate_failures"):
            self.assertNotIn(key, loaded_old.public())           # 응답 형식은 그대로

    def test_style_and_character_persist_public_and_drive_prompt(self):
        g = self.store.create_guest()
        c = self.store.new_contact(g, "지우", "할머니", "cute", "girl")
        self.store.save_contact(c)
        for source in (c, GuestStore(self.root).get_contact(g.id, c.id)):
            self.assertEqual((source.speech_style, source.character), ("cute", "girl"))
            pub = source.public()
            self.assertEqual((pub["speech_style"], pub["character"]), ("cute", "girl"))
            self.assertIn("[말투 — 기본: 애교 많은 말투]", source.prompt())
            self.assertIn("[인물]", source.prompt())
        with open(os.path.join(c.dir, "contact.json"), encoding="utf-8") as f:
            on_disk = json.load(f)
        self.assertEqual((on_disk["speech_style"], on_disk["character"]), ("cute", "girl"))

    def test_old_contact_file_loads_with_defaults(self):
        g = self.store.create_guest()
        old = self._contact(g, "예전")
        path = os.path.join(old.dir, "contact.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        del data["speech_style"], data["character"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        loaded = GuestStore(self.root).get_contact(g.id, old.id)
        self.assertEqual((loaded.speech_style, loaded.character), ("friendly", ""))
        self.assertEqual((loaded.public()["speech_style"], loaded.public()["character"]), ("friendly", ""))
        self.assertIn("[말투 — 기본: 친근한 말투]", loaded.prompt())
        self.assertNotIn("[인물]", loaded.prompt())

    def test_unknown_values_are_normalized(self):
        g = self.store.create_guest()
        c = self.store.new_contact(g, "가", "", "zzz", "robot")
        self.assertEqual((c.speech_style, c.character), ("friendly", ""))
        self.store.save_contact(c)
        path = os.path.join(c.dir, "contact.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["speech_style"], data["character"] = 7, ["x"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        loaded = GuestStore(self.root).get_contact(g.id, c.id)
        self.assertEqual((loaded.speech_style, loaded.character), ("friendly", ""))

    def test_contact_limit_and_order(self):
        g = self.store.create_guest()
        with mock.patch.object(guest_store, "MAX_CONTACTS_PER_GUEST", 2):
            a = self._contact(g, "가", created_at=1.0)
            b = self._contact(g, "나", created_at=2.0, last_called_at=10.0)
            with self.assertRaises(ContactLimitError):
                self.store.new_contact(g, "다")
        self.assertEqual([c.id for c in self.store.list_contacts(g.id)], [b.id, a.id])   # 최근 통화 먼저

    def test_other_guest_and_bad_ids_see_nothing(self):
        g1, g2 = self.store.create_guest(), self.store.create_guest()
        c = self._contact(g1)
        self.assertIsNone(self.store.get_contact(g2.id, c.id))
        self.assertIsNone(self.store.get_contact(g1.id, "../" + c.id[:9]))
        self.assertEqual(self.store.list_contacts(g2.id), [])

    def test_delete_guest_marks_contacts_and_blocks_late_writes(self):
        g = self.store.create_guest()
        c = self._contact(g)
        self.store.delete_guest(g.id)
        self.assertTrue(c.deleted)
        self.assertFalse(os.path.exists(g.dir))
        os.makedirs(c.dir)                                      # SadTalker 가 출력 폴더를 다시 만든 상황에서
        self.store.save_contact(c)                              # 준비 스레드가 늦게 저장해도
        self.assertFalse(os.path.exists(os.path.join(c.dir, "contact.json")))   # deleted 라 쓰지 않는다
        self.store.purge_deleted(c)
        self.assertFalse(os.path.exists(g.dir))
        self.assertIsNone(self.store.get_guest(g.id))
        self.assertEqual(os.listdir(self.root), [])             # 쓰레기 폴더도 남지 않는다

    def test_new_contact_after_guest_deleted_raises(self):
        g = self.store.create_guest()
        self.store.delete_guest(g.id)
        with self.assertRaises(GuestNotFound):
            self.store.new_contact(g, "엄마")
        self.assertFalse(os.path.exists(g.dir))                 # 지운 게스트 폴더를 되살리지 않는다

    def test_rmtree_runs_outside_the_lock(self):
        g = self.store.create_guest()
        c = self._contact(g)
        free = []

        def probe(path, *a, **k):                               # 다른 스레드가 그동안 락을 잡을 수 있어야 한다
            t = threading.Thread(target=lambda: free.append(self.store._lock.acquire(timeout=1) and
                                                            (self.store._lock.release() or True)))
            t.start()
            t.join()

        with mock.patch.object(guest_store.shutil, "rmtree", side_effect=probe):
            self.store.delete_contact(g.id, c.id)
            self.store.delete_guest(g.id)
        self.assertEqual(free, [True, True])

    def test_sweep_orphans(self):
        live = self.store.create_guest()
        old_orphan = os.path.join(self.root, "a" * 32)
        new_orphan = os.path.join(self.root, "b" * 32)
        trash = os.path.join(self.root, ".trash-0123")
        for d in (old_orphan, new_orphan, trash):
            os.makedirs(os.path.join(d, "contacts"))
        now = time.time()
        os.utime(old_orphan, (now - 2 * guest_store.ORPHAN_GRACE_S,) * 2)
        self.assertEqual(self.store.sweep_orphans(now), 2)
        self.assertEqual(sorted(os.listdir(self.root)), sorted([live.id, "b" * 32]))   # 새 고아(유예 중)·진짜 게스트는 남는다
        unreadable = os.path.join(self.root, "c" * 32)            # guest.json 이 있는데 잠깐 못 읽는 게스트는 지우지 않는다
        os.makedirs(unreadable)
        with open(os.path.join(unreadable, "guest.json"), "w", encoding="utf-8") as f:
            f.write("{broken")
        os.utime(unreadable, (now - 2 * guest_store.ORPHAN_GRACE_S,) * 2)
        self.assertEqual(self.store.sweep_orphans(now), 0)
        self.assertTrue(os.path.exists(unreadable))

    def test_expiry_uses_last_active_and_touch_persists(self):
        g = self.store.create_guest()
        now = time.time()
        self.assertEqual(self.store.expired_guest_ids(ttl=100, now=now + 50), [])
        self.assertEqual(self.store.expired_guest_ids(ttl=100, now=now + 500), [g.id])
        old = now - 1000                                        # 디스크의 last_active 를 옛날로 두고
        guest_store._write_json(os.path.join(g.dir, "guest.json"), {"id": g.id, "created_at": old, "last_active": old})
        store2 = GuestStore(self.root)
        g2 = store2.get_guest(g.id)
        self.assertEqual(g2.last_active, old)
        with mock.patch.object(guest_store, "GUEST_TOUCH_PERSIST_S", 0):
            store2.touch_guest(g2)                              # touch 가 실제로 디스크에 쓰는지
        self.assertGreater(GuestStore(self.root).get_guest(g.id).last_active, now - 1)


if __name__ == "__main__":
    unittest.main()

"""server.py · session_manager.py 계약 테스트 (GPU·네트워크 없음 — 파이프라인은 가짜로 대체).

실행: .venv/Scripts/python.exe -m unittest discover -s backend/tests
"""

import asyncio
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
import session_manager  # noqa: E402
from avatar import FaceNotFoundError  # noqa: E402
from persona import PersonaResult  # noqa: E402
from pipeline import TurnResult, STAGE_LLM, STAGE_TTS, STAGE_VIDEO  # noqa: E402
from session_manager import Job, Session, SessionManager  # noqa: E402

SID = "0123456789ab"


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="socall_test_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def add_session(self, mgr, sid=SID, **kw):
        d = os.path.join(self.tmp, sid)
        os.makedirs(d, exist_ok=True)
        s = Session(session_id=sid, session_dir=d, persona="p", source_image=os.path.join(d, "source.jpg"),
                    ref_audio=os.path.join(d, "ref_audio.wav"), **kw)
        mgr._sessions[sid] = s
        return s


class MediaTests(TempDirCase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.tmp, SID))
        with open(os.path.join(self.tmp, SID, "idle_0.mp4"), "wb") as f:
            f.write(b"fake-mp4")
        with open(os.path.join(self.tmp, "secret.txt"), "w") as f:
            f.write("secret")
        p = mock.patch.object(server, "SESSION_DIR", self.tmp)
        p.start()
        self.addCleanup(p.stop)
        self.client = TestClient(server.app)

    def test_serves_valid_file_with_type(self):
        r = self.client.get(f"/media/{SID}/idle_0.mp4")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "video/mp4")
        self.assertEqual(r.content, b"fake-mp4")

    def test_rejects_bad_session_id_and_filename(self):
        # 핸들러에 직접 — HTTP 클라이언트는 ../ 를 정규화해 다른 라우트(SPA 폴백)로 보내 버린다.
        for sid, name in (
            (SID, "../secret.txt"),        # 경로 탈출
            (SID, "secret.txt"),           # 허용하지 않는 확장자
            ("../x", "idle_0.mp4"),        # sid 형식 위반
            (SID.upper(), "idle_0.mp4"),   # 대문자 sid
            (SID, "idle_0.mp4\n"),         # 끝 개행 (re.match + $ 였다면 통과)
            (SID, "nope.mp4"),             # 형식은 맞지만 없는 파일
        ):
            with self.subTest(sid=sid, name=name):
                r = asyncio.run(server.serve_media(sid, name))
                self.assertEqual(r.status_code, 404)

    def test_encoded_traversal_never_serves_outside_file(self):
        for path in (f"/media/{SID}/..%2Fsecret.txt", "/media/..%2F..%2F/secret.txt", f"/media/{SID}/%2e%2e/secret.txt"):
            with self.subTest(path=path):
                self.assertNotIn(b"secret", self.client.get(path).content)


class UploadLimitTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app)
        self.files = {"photo": ("a.jpg", b"x" * 20, "image/jpeg"), "audio": ("a.wav", b"y" * 5, "audio/wav")}

    def test_oversized_photo_is_rejected_before_session(self):
        with mock.patch.object(server, "MAX_PHOTO_BYTES", 10), \
                mock.patch.object(server.manager, "create_session") as create:
            r = self.client.post("/api/session", files=self.files, data={"chat_history": "대화"})
        self.assertEqual(r.status_code, 413)
        self.assertIn("사진", r.json()["error"])
        create.assert_not_called()

    def test_empty_audio_is_rejected(self):
        files = dict(self.files, audio=("a.wav", b"", "audio/wav"))
        with mock.patch.object(server.manager, "create_session") as create:
            r = self.client.post("/api/session", files=files, data={"chat_history": "대화"})
        self.assertEqual(r.status_code, 400)
        create.assert_not_called()

    def test_content_length_guard(self):
        with mock.patch.object(server, "MAX_SESSION_BODY", 100):
            r = self.client.post("/api/session", files=self.files, data={"chat_history": "대" * 200})
        self.assertEqual(r.status_code, 413)


class CreateSessionTests(TempDirCase):
    def test_face_not_found_returns_422_and_discards_session(self):
        files = {"photo": ("a.jpg", b"img", "image/jpeg"), "audio": ("a.wav", b"wav", "audio/wav")}
        with mock.patch.object(session_manager, "SESSION_DIR", self.tmp), \
                mock.patch.object(session_manager, "resolve_persona", return_value=PersonaResult("p")), \
                mock.patch.object(session_manager, "generate_idle_videos",
                                  side_effect=FaceNotFoundError("사진에서 얼굴을 찾지 못했어요.")):
            r = TestClient(server.app).post("/api/session", files=files, data={"chat_history": "대화"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("얼굴", r.json()["error"])
        self.assertEqual(os.listdir(self.tmp), [])      # 세션 폴더도 지워졌다
        self.assertEqual(server.manager._sessions, {})


class MessageTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(server.app)

    def tearDown(self):
        server.manager._sessions.pop(SID, None)

    def test_validation(self):
        self.add_session(server.manager)
        cases = [
            ("not json", 400),
            ('["list"]', 400),
            ('{"session_id": "%s", "text": "   "}' % SID, 400),
            ('{"session_id": "%s", "text": 5}' % SID, 400),
            ('{"session_id": "%s", "text": "%s"}' % (SID, "가" * 501), 400),
            ('{"session_id": "ffffffffffff", "text": "안녕"}', 404),
        ]
        for body, status in cases:
            with self.subTest(body=body[:40]):
                r = self.client.post("/api/message", content=body, headers={"Content-Type": "application/json"})
                self.assertEqual(r.status_code, status)
                self.assertIn("error", r.json())

    def test_job_completion_is_pushed_over_ws(self):
        """폴링 없이 SessionManager 리스너 → WS 로 job_complete 가 온다."""
        stages = []

        def fake_run_turn(*, on_stage, turn_id, **_):
            for st in (STAGE_LLM, STAGE_TTS, STAGE_VIDEO):
                on_stage(st, None if st == STAGE_LLM else "반가워")
                stages.append(st)
            return TurnResult("반가워", f"response_{turn_id}.wav", f"response_{turn_id}.mp4")

        session = self.add_session(server.manager)
        with mock.patch.object(session_manager, "run_turn", side_effect=fake_run_turn), \
                TestClient(server.app) as client, client.websocket_connect(f"/ws/{SID}") as ws:
            r = client.post("/api/message", json={"session_id": SID, "text": " 안녕 "})
            self.assertEqual(r.status_code, 200)
            job_id = r.json()["job_id"]
            msg = ws.receive_json()
        self.assertEqual(msg["type"], "job_complete")
        self.assertEqual(msg["job_id"], job_id)
        self.assertEqual(msg["status"], "done")
        self.assertEqual(msg["video_url"], f"/media/{SID}/response_{job_id}.mp4")
        self.assertEqual(stages, [STAGE_LLM, STAGE_TTS, STAGE_VIDEO])
        self.assertEqual(session.conversation_history,
                         [{"role": "user", "content": "안녕"}, {"role": "assistant", "content": "반가워"}])

    def test_unexpected_error_is_generic(self):
        session = self.add_session(server.manager)
        mgr = server.manager
        job = Job(job_id="j1")
        session.jobs["j1"] = job
        with mock.patch.object(session_manager, "run_turn", side_effect=RuntimeError("C:\\secret\\path")), \
                self.assertLogs("session_manager", "ERROR"):
            mgr._run_pipeline(session, job)
        self.assertEqual(job.status, "error")
        self.assertNotIn("secret", job.error)


class CleanupTests(TempDirCase):
    def test_ttl_uses_last_active_and_spares_active_jobs(self):
        mgr = SessionManager()
        now = time.time()
        old_idle = self.add_session(mgr, "aaaaaaaaaaaa", created_at=now - 9000, last_active=now - 4000)
        old_busy = self.add_session(mgr, "bbbbbbbbbbbb", created_at=now - 9000, last_active=now - 4000)
        old_busy.jobs["j"] = Job(job_id="j", status="processing")
        long_call = self.add_session(mgr, "cccccccccccc", created_at=now - 9000, last_active=now - 10)

        removed = mgr.cleanup_expired(ttl=3600, now=now)

        self.assertEqual(removed, ["aaaaaaaaaaaa"])
        self.assertFalse(os.path.exists(old_idle.session_dir))
        self.assertIn("bbbbbbbbbbbb", mgr._sessions)    # 작업 중이면 보류
        self.assertIn("cccccccccccc", mgr._sessions)    # 생성은 오래됐어도 방금 활동
        self.assertTrue(os.path.exists(long_call.session_dir))

    def test_get_session_touches(self):
        mgr = SessionManager()
        s = self.add_session(mgr, last_active=0.0)
        mgr.get_session(SID)
        self.assertGreater(s.last_active, 0.0)


if __name__ == "__main__":
    unittest.main()

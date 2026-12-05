"""server.py · session_manager.py 계약 테스트 (GPU·네트워크 없음 — 파이프라인은 가짜로 대체).

실행: .venv/Scripts/python.exe -m unittest discover -s backend/tests
"""

import asyncio
import os

import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
server.WARMUP_ON_START = False  # lifespan 이 TTS·SadTalker 를 올리지 않게 (LOG D25)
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
        kw.setdefault("state", "ready")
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

    def test_serves_only_client_facing_files(self):
        # 응답 영상·음성과 사진은 내주고, 원본 목소리·idle 무음 wav 는 파일이 있어도 404 (LOG D24)
        d = os.path.join(self.tmp, SID)
        for name in ("response_0a1b2c3d.wav", "source.jpg", "ref_audio.wav", "idle_0.wav"):
            with open(os.path.join(d, name), "wb") as f:
                f.write(b"data")
        for name, ctype in (("response_0a1b2c3d.wav", "audio/wav"), ("source.jpg", "image/jpeg")):
            with self.subTest(name=name):
                r = self.client.get(f"/media/{SID}/{name}")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.headers["content-type"], ctype)
        for name in ("ref_audio.wav", "idle_0.wav", "response_xyz.mp4", "source.png"):
            with self.subTest(name=name):
                self.assertEqual(asyncio.run(server.serve_media(SID, name)).status_code, 404)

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

    def test_chunked_body_without_content_length_is_cut_off(self):
        # Content-Length 없는 청크 전송도 받은 바이트를 세어 413 (D23 리뷰 반영, LOG D24)
        import httpx
        req = httpx.Request("POST", "http://t/api/session", files=self.files, data={"chat_history": "대" * 200})
        body = req.read()
        chunks = [body[i:i + 64] for i in range(0, len(body), 64)]
        with mock.patch.object(server, "MAX_SESSION_BODY", 100), \
                mock.patch.object(server.manager, "create_session") as create:
            r = self.client.post("/api/session", content=iter(chunks),
                                 headers={"content-type": req.headers["content-type"]})
        self.assertEqual(r.status_code, 413)
        self.assertIn("너무 커요", r.json()["error"])
        create.assert_not_called()


class WebSocketTests(TempDirCase):
    def test_unknown_session_is_closed_with_4404(self):
        from starlette.websockets import WebSocketDisconnect
        mgr = SessionManager()
        with mock.patch.object(server, "manager", mgr):
            client = TestClient(server.app)
            for sid in ("ffffffffffff", "NOT_A_SID"):  # 없는 세션 · 형식 위반
                with self.subTest(sid=sid):
                    with self.assertRaises(WebSocketDisconnect) as cm:
                        with client.websocket_connect(f"/ws/{sid}") as ws:
                            ws.receive_text()
                    self.assertEqual(cm.exception.code, server.WS_CLOSE_NOT_FOUND)


class CreateSessionTests(TempDirCase):
    """POST /api/session 은 바로 돌아오고, 분석 ∥ idle 준비 상태를 GET·WS 로 알린다 (LOG D24)."""

    FILES = {"photo": ("a.jpg", b"img", "image/jpeg"), "audio": ("a.wav", b"wav", "audio/wav")}

    def tearDown(self):
        server.manager._sessions.clear()

    def _patches(self, idle):
        def save(data, dst, *a, **k):  # 입력 정규화(test_media 에서 검증)는 원본 저장으로 대체
            with open(dst, "wb") as f:
                f.write(data)
        return (mock.patch.object(session_manager, "SESSION_DIR", self.tmp),
                mock.patch.object(session_manager, "prepare_source_image", side_effect=save),
                mock.patch.object(session_manager, "prepare_reference_audio", side_effect=save),
                mock.patch.object(session_manager, "resolve_persona",
                                  return_value=PersonaResult("동적", {"speech_level": "반말"}, None, True)),
                mock.patch.object(session_manager, "generate_idle_videos", side_effect=idle))

    def _wait_state(self, client, sid, want, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            body = client.get(f"/api/session/{sid}").json()
            if body["state"] == want:
                return body
            time.sleep(0.02)
        self.fail(f"state {want} not reached: {body}")

    def test_returns_immediately_then_becomes_ready_with_ws_updates(self):
        gate = threading.Event()

        def idle(src, out, count, on_video):
            gate.wait(5)
            for k in range(1, count + 1):
                on_video(k)
            return [os.path.join(out, f"idle_{k}.mp4") for k in range(count)]

        a, b, c, d, e = self._patches(idle)
        with a, b, c, d, e, TestClient(server.app) as client:
            r = client.post("/api/session", files=self.FILES, data={"chat_history": "대화", "name": "엄마"})
            self.assertEqual(r.status_code, 200)
            sid = r.json()["session_id"]
            self.assertEqual(r.json()["state"], "preparing")          # idle 이 막혀 있어도 응답은 온다
            # 준비 중 메시지는 409
            m = client.post("/api/message", json={"session_id": sid, "text": "안녕"})
            self.assertEqual(m.status_code, 409)
            with client.websocket_connect(f"/ws/{sid}") as ws:
                gate.set()
                seen = []
                while not seen or seen[-1]["state"] != "ready":
                    seen.append(ws.receive_json())
            body = self._wait_state(client, sid, "ready")
        self.assertTrue(all(x["type"] == "session_state" for x in seen))
        self.assertEqual(body["idle_done"], body["idle_total"])
        self.assertTrue(body["persona_analyzed"])
        self.assertNotIn("동적", str(body))                            # 페르소나 내용은 싣지 않는다
        self.assertEqual(server.manager.get_session(sid).persona, "동적")

    def test_face_not_found_becomes_error_state(self):
        def idle(*a, **k):
            raise FaceNotFoundError("사진에서 얼굴을 찾지 못했어요.")

        a, b, c, d, e = self._patches(idle)
        with a, b, c, d, e, TestClient(server.app) as client:
            sid = client.post("/api/session", files=self.FILES, data={"chat_history": "대화"}).json()["session_id"]
            body = self._wait_state(client, sid, "error")
        self.assertIn("얼굴", body["error"])

    def test_unknown_session_state_is_404(self):
        self.assertEqual(TestClient(server.app).get("/api/session/ffffffffffff").status_code, 404)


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

    def test_job_stages_then_completion_are_pushed_over_ws_in_order(self):
        """폴링 없이 SessionManager 리스너 → WS 로 job_stage(llm·tts·video) → job_complete 순서."""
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
            msgs = [ws.receive_json() for _ in range(4)]
        self.assertEqual([m["type"] for m in msgs], ["job_stage"] * 3 + ["job_complete"])
        self.assertEqual([m.get("stage") for m in msgs[:3]], [STAGE_LLM, STAGE_TTS, STAGE_VIDEO])
        self.assertEqual(msgs[1]["response_text"], "반가워")              # TTS 단계에서 텍스트 선표시
        msg = msgs[3]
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

    def test_failed_turn_rolls_back_only_its_messages(self):
        session = self.add_session(server.manager)
        mgr = server.manager
        earlier = {"role": "user", "content": "앞선 말"}
        session.conversation_history.append(earlier)

        def fail_after_llm(*, on_stage, **_):
            on_stage(STAGE_LLM, None)
            on_stage(STAGE_TTS, "답")                       # 응답이 history 에 들어간 뒤
            raise session_manager.TTSError("음성 합성 실패")

        with mock.patch.object(session_manager, "run_turn", side_effect=fail_after_llm), \
                mock.patch.object(mgr._gpu, "submit", side_effect=lambda fn, *a: fn(*a)):
            job_id = mgr.submit_message(SID, "다시 보낼 말")
        job = session.jobs[job_id]
        self.assertEqual(job.status, "error")
        self.assertEqual(job.error, "음성 합성 실패")
        self.assertEqual(session.conversation_history, [earlier])    # 이 턴의 user·assistant 만 제거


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

"""server.py · session_manager.py 계약 테스트 (GPU·네트워크 없음 — 파이프라인은 가짜로 대체).

실행: .venv/Scripts/python.exe -m unittest discover -s backend/tests
"""

import asyncio
import concurrent.futures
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

from fastapi.testclient import TestClient  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

import server  # noqa: E402
server.WARMUP_ON_START = False  # lifespan 이 TTS·SadTalker 를 올리지 않게 (LOG D25)
import guest_store  # noqa: E402
import session_manager  # noqa: E402
import pipeline  # noqa: E402
from avatar import AvatarError, FaceNotFoundError  # noqa: E402
from config import GUEST_COOKIE  # noqa: E402
from guest_store import GuestStore  # noqa: E402
from persona import PersonaResult  # noqa: E402
from pipeline import Segment, TurnResult, STAGE_LLM, STAGE_TTS, STAGE_VIDEO  # noqa: E402
from session_manager import Job, Session, SessionManager  # noqa: E402

SID = "0123456789ab"
FILES = {"photo": ("a.jpg", b"img", "image/jpeg"), "audio": ("a.wav", b"wav", "audio/wav")}


def _req(gid: str) -> Request:
    """핸들러를 직접 부를 때 쓰는 쿠키 달린 요청 (HTTP 클라이언트는 ../ 를 정규화해 버린다)."""
    return Request({"type": "http", "headers": [(b"cookie", f"{GUEST_COOKIE}={gid}".encode())]})


class TempDirCase(unittest.TestCase):
    """임시 게스트 저장소 + 세션 폴더로 server.manager 를 돌린다. self.client 는 self.guest 의 쿠키를 단다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="socall_test_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = GuestStore(os.path.join(self.tmp, "guests"))
        for p in (mock.patch.object(server.manager, "store", self.store),
                  mock.patch.object(session_manager, "SESSION_DIR", os.path.join(self.tmp, "sessions"))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(server.manager._sessions.clear)
        self.guest = self.store.create_guest()
        self.client = self.client_for(self.guest.id)

    @staticmethod
    def client_for(gid: str | None) -> TestClient:
        client = TestClient(server.app)
        if gid:  # 서버가 내려주는 쿠키(Domain 없음 → testserver.local)와 같은 자리에 둬야 덮어써진다
            client.cookies.set(GUEST_COOKIE, gid, domain="testserver.local")
        return client

    def add_session(self, mgr, sid=SID, **kw):
        d = os.path.join(self.tmp, sid)
        os.makedirs(d, exist_ok=True)
        kw.setdefault("state", "ready")
        kw.setdefault("guest_id", self.guest.id)
        s = Session(session_id=sid, session_dir=d, persona="p", source_image=os.path.join(d, "source.jpg"),
                    ref_audio=os.path.join(d, "ref_audio.wav"), **kw)
        mgr._sessions[sid] = s
        return s


class MediaTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.contact_dir = os.path.join(self.tmp, "contact")
        os.makedirs(self.contact_dir)
        for name, data in (("idle_0.mp4", b"fake-mp4"), ("source.jpg", b"jpg"), ("ref_audio.wav", b"voice")):
            with open(os.path.join(self.contact_dir, name), "wb") as f:
                f.write(data)
        with open(os.path.join(self.tmp, "secret.txt"), "w") as f:
            f.write("secret")
        s = self.add_session(server.manager)
        s.idle_videos = [os.path.join(self.contact_dir, "idle_0.mp4")]
        s.source_image = os.path.join(self.contact_dir, "source.jpg")
        s.ref_audio = os.path.join(self.contact_dir, "ref_audio.wav")

    def test_idle_and_photo_come_from_contact_folder(self):
        r = self.client.get(f"/media/{SID}/idle_0.mp4")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "video/mp4")
        self.assertEqual(r.content, b"fake-mp4")
        r = self.client.get(f"/media/{SID}/source.jpg")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "image/jpeg"))

    def test_other_guest_and_no_cookie_get_404(self):
        other = self.store.create_guest()
        for client in (self.client_for(other.id), self.client_for(None)):
            self.assertEqual(client.get(f"/media/{SID}/idle_0.mp4").status_code, 404)

    def test_rejects_bad_session_id_and_filename(self):
        gid = self.guest.id
        for sid, name in (
            (SID, "../secret.txt"),        # 경로 탈출
            (SID, "secret.txt"),           # 허용하지 않는 확장자
            ("../x", "idle_0.mp4"),        # sid 형식 위반
            (SID.upper(), "idle_0.mp4"),   # 대문자 sid
            (SID, "idle_0.mp4\n"),         # 끝 개행 (re.match + $ 였다면 통과)
            (SID, "idle_5.mp4"),           # 형식은 맞지만 없는 영상
        ):
            with self.subTest(sid=sid, name=name):
                self.assertEqual(asyncio.run(server.serve_media(sid, name, _req(gid))).status_code, 404)

    def test_serves_only_client_facing_files(self):
        # 응답 영상·음성은 세션 폴더에서. 원본 목소리·idle 무음 wav 는 파일이 있어도 404 (LOG D24)
        d = os.path.join(self.tmp, SID)
        for name in ("response_0a1b2c3d_00.wav", "response_0a1b2c3d.mp4", "ref_audio.wav", "idle_0.wav"):
            with open(os.path.join(d, name), "wb") as f:
                f.write(b"data")
        r = self.client.get(f"/media/{SID}/response_0a1b2c3d_00.wav")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "audio/wav"))
        # 조각 번호 없는 옛 이름(response_<8hex>.mp4)은 파일이 있어도 404 (LOG D30)
        for name in ("ref_audio.wav", "idle_0.wav", "response_xyz.mp4", "response_0a1b2c3d.mp4",
                     "response_0a1b2c3d_0.mp4", "response_0a1b2c3d_000.mp4", "source.png"):
            with self.subTest(name=name):
                self.assertEqual(asyncio.run(server.serve_media(SID, name, _req(self.guest.id))).status_code, 404)

    def test_encoded_traversal_never_serves_outside_file(self):
        for path in (f"/media/{SID}/..%2Fsecret.txt", "/media/..%2F..%2F/secret.txt", f"/media/{SID}/%2e%2e/secret.txt"):
            with self.subTest(path=path):
                self.assertNotIn(b"secret", self.client.get(path).content)


class GuestApiTests(TempDirCase):
    def test_create_sets_httponly_cookie_and_is_idempotent(self):
        client = self.client_for(None)
        self.assertEqual(client.get("/api/guest").status_code, 401)
        r = client.post("/api/guest")
        self.assertEqual(r.status_code, 200)
        cookie = r.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)
        gid = client.cookies.get(GUEST_COOKIE)
        self.assertIsNotNone(self.store.get_guest(gid))
        client.post("/api/guest")                                    # 다시 눌러도 같은 게스트
        self.assertEqual(client.cookies.get(GUEST_COOKIE), gid)
        self.assertEqual(client.get("/api/guest").json()["contact_count"], 0)

    def test_cross_site_writes_are_rejected(self):
        # 다른 사이트의 자동 제출 폼이 게스트 쿠키를 새 게스트로 덮어쓰거나 데이터를 지우지 못한다 (리뷰 D26)
        for headers in ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
                        {"Origin": "https://evil.example"}, {"Origin": "null"}):
            with self.subTest(headers=headers):
                r = self.client.post("/api/guest", headers=headers)
                self.assertEqual(r.status_code, 403)
                self.assertNotIn("set-cookie", r.headers)
                self.assertEqual(self.client.delete("/api/guest", headers=headers).status_code, 403)
                self.assertEqual(self.client.post("/api/contacts", files=FILES, data={"name": "엄마"},
                                                  headers=headers).status_code, 403)
        self.assertIsNotNone(self.store.get_guest(self.guest.id))
        self.assertEqual(self.client.cookies.get(GUEST_COOKIE), self.guest.id)
        for headers in ({"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"},
                        {"Origin": "http://testserver"}, {}):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.post("/api/guest", headers=headers).status_code, 200)
        self.assertEqual(self.client.cookies.get(GUEST_COOKIE), self.guest.id)   # 같은 출처 POST 는 그대로
        self.assertEqual(self.client.get("/api/guest", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 200)

    def test_empty_owner_matches_nothing(self):
        self.add_session(server.manager, guest_id="")             # 주인 없는 세션이 있어도
        self.assertIsNone(server.manager.get_session(SID, owner=""))
        self.assertEqual(self.client_for(None).get(f"/api/session/{SID}").status_code, 404)   # 쿠키 없는 요청에 열리지 않는다

    def test_stale_cookie_gets_a_new_guest(self):
        client = self.client_for("f" * 32)                         # 형식은 맞지만 서버에 없는 게스트
        self.assertEqual(client.get("/api/guest").status_code, 401)
        client.post("/api/guest")
        self.assertNotEqual(client.cookies.get(GUEST_COOKIE), "f" * 32)

    def test_delete_removes_everything_and_clears_cookie(self):
        self.add_session(server.manager)
        r = self.client.delete("/api/guest")
        self.assertEqual(r.status_code, 200)
        self.assertIn(GUEST_COOKIE, r.headers["set-cookie"])
        self.assertIsNone(self.store.get_guest(self.guest.id))
        self.assertNotIn(SID, server.manager._sessions)

    def test_contact_routes_require_guest(self):
        client = self.client_for(None)
        for method, path in (("get", "/api/contacts"), ("get", "/api/contacts/0123456789ab"),
                             ("post", "/api/contacts/0123456789ab/call"), ("delete", "/api/contacts/0123456789ab")):
            with self.subTest(path=path):
                self.assertEqual(getattr(client, method)(path).status_code, 401)
        self.assertEqual(client.post("/api/contacts", files=FILES, data={"name": "엄마"}).status_code, 401)


class UploadLimitTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.files = {"photo": ("a.jpg", b"x" * 20, "image/jpeg"), "audio": ("a.wav", b"y" * 5, "audio/wav")}

    def test_oversized_photo_is_rejected_before_contact(self):
        with mock.patch.object(server, "MAX_PHOTO_BYTES", 10), \
                mock.patch.object(server.manager, "create_contact") as create:
            r = self.client.post("/api/contacts", files=self.files, data={"name": "엄마"})
        self.assertEqual(r.status_code, 413)
        self.assertIn("사진", r.json()["error"])
        create.assert_not_called()

    def test_empty_audio_missing_name_long_name(self):
        with mock.patch.object(server.manager, "create_contact") as create:
            for data, files in (({"name": "엄마"}, dict(self.files, audio=("a.wav", b"", "audio/wav"))),
                                ({"name": "  "}, self.files),
                                ({"name": "가" * 31}, self.files)):
                with self.subTest(data=data):
                    self.assertEqual(self.client.post("/api/contacts", files=files, data=data).status_code, 400)
        create.assert_not_called()

    def test_content_length_guard(self):
        with mock.patch.object(server, "MAX_UPLOAD_BODY", 100):
            r = self.client.post("/api/contacts", files=self.files, data={"chat_history": "대" * 200})
        self.assertEqual(r.status_code, 413)

    def test_chunked_body_without_content_length_is_cut_off(self):
        # Content-Length 없는 청크 전송도 받은 바이트를 세어 413 (D23 리뷰 반영, LOG D24)
        import httpx
        req = httpx.Request("POST", "http://t/api/contacts", files=self.files, data={"chat_history": "대" * 200})
        body = req.read()
        chunks = [body[i:i + 64] for i in range(0, len(body), 64)]
        with mock.patch.object(server, "MAX_UPLOAD_BODY", 100), \
                mock.patch.object(server.manager, "create_contact") as create:
            r = self.client.post("/api/contacts", content=iter(chunks),
                                 headers={"content-type": req.headers["content-type"]})
        self.assertEqual(r.status_code, 413)
        self.assertIn("너무 커요", r.json()["error"])
        create.assert_not_called()


class WebSocketTests(TempDirCase):
    def test_unknown_or_foreign_session_is_closed_with_4404(self):
        self.add_session(server.manager)
        other = self.client_for(self.store.create_guest().id)
        for client, sid in ((self.client, "ffffffffffff"), (self.client, "NOT_A_SID"), (other, SID)):
            with self.subTest(sid=sid):
                with self.assertRaises(WebSocketDisconnect) as cm:
                    with client.websocket_connect(f"/ws/{sid}") as ws:
                        ws.receive_text()
                self.assertEqual(cm.exception.code, server.WS_CLOSE_NOT_FOUND)


class ContactFlowTests(TempDirCase):
    """연락처 만들기 → 준비(말투 ∥ 대기 영상) → 걸기. 준비된 연락처는 다시 걸면 바로 ready (LOG D26)."""

    def setUp(self):
        super().setUp()
        self.idle_calls = 0
        self.gate = threading.Event()
        self.gate.set()

        def save(data, dst, *a, **k):  # 입력 정규화(test_media 에서 검증)는 원본 저장으로 대체
            with open(dst, "wb") as f:
                f.write(data)

        for p in (mock.patch.object(session_manager, "prepare_source_image", side_effect=save),
                  mock.patch.object(session_manager, "prepare_reference_audio", side_effect=save),
                  mock.patch.object(session_manager, "resolve_persona",
                                    return_value=PersonaResult("동적 프롬프트", {"speech_level": "반말"}, None, True)),
                  mock.patch.object(session_manager, "generate_idle_videos", side_effect=self.fake_idle)):
            p.start()
            self.addCleanup(p.stop)
        # 백그라운드 준비 작업을 모아 두었다가, 목을 풀기 전에 끝나기를 기다린다(진짜 Gemini·SadTalker 가 돌지 않게)
        self.futures = []
        for pool in (server.manager._io, server.manager._gpu):
            def tracked(fn, *a, _submit=pool.submit, **k):
                f = _submit(fn, *a, **k)
                self.futures.append(f)
                return f
            pool.submit = tracked
            self.addCleanup(delattr, pool, "submit")
        self.addCleanup(lambda: concurrent.futures.wait(self.futures, timeout=10))

    def fake_idle(self, src, out, count, on_video, legacy_paths=None):
        self.idle_calls += 1
        self.gate.wait(5)
        paths = []
        for k in range(count):
            path = os.path.join(out, f"idle_{k}.mp4")
            with open(path, "wb") as f:
                f.write(b"v")
            paths.append(path)
            on_video(k + 1)
        return paths

    def create(self, client=None, **data):
        data.setdefault("name", "엄마")
        data.setdefault("chat_history", "엄마: 밥은 먹었니")
        r = (client or self.client).post("/api/contacts", files=FILES, data=data)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["contact"]

    def wait_contact(self, cid, want, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            body = self.client.get(f"/api/contacts/{cid}").json()["contact"]
            if body["state"] == want:
                return body
            time.sleep(0.02)
        self.fail(f"contact state {want} not reached: {body}")

    def test_style_and_character_form_fields(self):
        calls = []
        real = session_manager.resolve_persona
        session_manager.resolve_persona.side_effect = lambda *a, **k: (calls.append(k), real.return_value)[1]
        self.addCleanup(setattr, session_manager.resolve_persona, "side_effect", None)
        with self.client as client:
            c = self.create(client, speech_style="calm", character="girl")
            self.assertEqual((c["speech_style"], c["character"]), ("calm", "girl"))
            self.wait_contact(c["id"], "ready")
            # 알 수 없는 값·빈값은 400 이 아니라 기본값
            d = self.create(client, speech_style="nope", character="robot")
            self.assertEqual((d["speech_style"], d["character"]), ("friendly", ""))
            e = self.create(client)
            self.assertEqual((e["speech_style"], e["character"]), ("friendly", ""))
            self.wait_contact(d["id"], "ready")
            self.wait_contact(e["id"], "ready")
            # 목록·상세에도 실린다
            got = client.get(f"/api/contacts/{c['id']}").json()["contact"]
            self.assertEqual((got["speech_style"], got["character"]), ("calm", "girl"))
        styles = sorted((k["style"], k["character"]) for k in calls)
        self.assertEqual(styles, [("calm", "girl"), ("friendly", ""), ("friendly", "")])

    def test_chatless_first_call_uses_style_and_character(self):
        with self.client as client:
            c = self.create(client, chat_history="", speech_style="cheerful", character="boy")
            self.wait_contact(c["id"], "ready")
            sid = client.post(f"/api/contacts/{c['id']}/call").json()["session_id"]
        prompt = server.manager.get_session(sid).persona
        self.assertIn("[말투 — 기본: 씩씩하고 활발한 말투]", prompt)
        self.assertIn("남자아이", prompt)

    def test_first_call_mirrors_preparation_then_recall_is_instant(self):
        self.gate.clear()
        with self.client as client:
            contact = self.create(client)
            self.assertEqual(contact["state"], "preparing")
            self.assertNotIn("persona_fields", contact)
            r = client.post(f"/api/contacts/{contact['id']}/call")
            sid = r.json()["session_id"]
            self.assertEqual(r.json()["state"], "preparing")
            self.assertEqual(client.post("/api/message", json={"session_id": sid, "text": "안녕"}).status_code, 409)
            with client.websocket_connect(f"/ws/{sid}") as ws:
                self.gate.set()
                seen = []
                while not seen or seen[-1]["state"] != "ready":
                    seen.append(ws.receive_json())
            state = client.get(f"/api/session/{sid}").json()
        self.assertEqual(state["contact_name"], "엄마")
        self.assertTrue(state["persona_analyzed"])
        self.assertNotIn("동적", json.dumps(state, ensure_ascii=False))           # 프롬프트는 싣지 않는다
        self.assertEqual(server.manager.get_session(sid).persona, "동적 프롬프트")
        ready = self.wait_contact(contact["id"], "ready")
        self.assertEqual(ready["call_count"], 1)

        # 다시 걸기 — 업로드·분석·대기 영상 없이 바로 ready
        r2 = self.client.post(f"/api/contacts/{contact['id']}/call")
        self.assertEqual(r2.json()["state"], "ready")
        self.assertEqual(self.idle_calls, 1)
        idle = self.client.get(f"/api/idle/{r2.json()['session_id']}").json()["idle_videos"]
        self.assertEqual(len(idle), 1)   # 한 개짜리 주기 루프 (LOG D31)
        self.assertEqual(self.client.get(idle[0]).content, b"v")

        # 디스크에는 대화 원문·프롬프트가 없다(DR-6)
        c = self.store.get_contact(self.guest.id, contact["id"])
        with open(os.path.join(c.dir, "contact.json"), encoding="utf-8") as f:
            on_disk = f.read()
        self.assertNotIn("밥은", on_disk)
        self.assertNotIn("동적 프롬프트", on_disk)
        self.assertEqual(self.client.get(f"/api/contacts/{contact['id']}/photo").content, b"img")

    def test_without_chat_history_uses_name_prompt(self):
        contact = self.create(chat_history="")
        self.wait_contact(contact["id"], "ready")
        session_manager.resolve_persona.assert_not_called()
        sid = self.client.post(f"/api/contacts/{contact['id']}/call").json()["session_id"]
        self.assertIn("엄마", server.manager.get_session(sid).persona)

    def test_limit_and_media_errors(self):
        with mock.patch.object(guest_store, "MAX_CONTACTS_PER_GUEST", 1):
            self.create()
            r = self.client.post("/api/contacts", files=FILES, data={"name": "아빠"})
        self.assertEqual(r.status_code, 409)

        from media import MediaInputError
        fresh = self.store.create_guest()
        with mock.patch.object(session_manager, "prepare_reference_audio",
                               side_effect=MediaInputError("목소리가 너무 짧아요.")):
            r = self.client_for(fresh.id).post("/api/contacts", files=FILES, data={"name": "아빠"})
        self.assertEqual((r.status_code, r.json()["error"]), (400, "목소리가 너무 짧아요."))
        self.assertEqual(self.store.list_contacts(fresh.id), [])                 # 실패한 연락처는 남지 않는다
        self.assertEqual(os.listdir(os.path.join(fresh.dir, "contacts")), [])

    def test_other_guest_sees_nothing(self):
        contact = self.create()
        self.wait_contact(contact["id"], "ready")
        sid = self.client.post(f"/api/contacts/{contact['id']}/call").json()["session_id"]
        other = self.client_for(self.store.create_guest().id)
        cid = contact["id"]
        for method, path in (("get", f"/api/contacts/{cid}"), ("get", f"/api/contacts/{cid}/photo"),
                             ("post", f"/api/contacts/{cid}/call"), ("delete", f"/api/contacts/{cid}"),
                             ("get", f"/api/session/{sid}"), ("get", f"/api/idle/{sid}"),
                             ("get", f"/api/history/{sid}"), ("get", f"/api/status/{sid}/abcdef12")):
            with self.subTest(path=path):
                self.assertEqual(getattr(other, method)(path).status_code, 404)
        server.manager.get_session(sid).jobs["abcdef12"] = Job(job_id="abcdef12", status="processing")
        self.assertEqual(self.client.get(f"/api/status/{sid}/abcdef12").status_code, 200)   # 주인에게는 있는 작업
        self.assertEqual(other.post("/api/message", json={"session_id": sid, "text": "안녕"}).status_code, 404)
        self.assertEqual(other.get("/api/contacts").json()["contacts"], [])

    def test_failed_preparation_is_retried_on_next_call(self):
        def broken(*a, **k):
            self.idle_calls += 1
            raise FaceNotFoundError("사진에서 얼굴을 찾지 못했어요.")

        with mock.patch.object(session_manager, "generate_idle_videos", side_effect=broken):
            contact = self.create()
            body = self.wait_contact(contact["id"], "error")
            self.assertIn("얼굴", body["error"])
            sid = self.client.post(f"/api/contacts/{contact['id']}/call").json()["session_id"]
            end = time.time() + 5
            while server.manager.get_session(sid).state != "error" and time.time() < end:
                time.sleep(0.02)
        self.assertEqual(self.idle_calls, 2)                       # 다시 걸면 대기 영상부터 다시 준비
        self.assertIn("얼굴", self.client.get(f"/api/session/{sid}").json()["error"])

    def test_sadtalker_error_text_is_not_shown(self):
        with mock.patch.object(session_manager, "generate_idle_videos",
                               side_effect=AvatarError("SadTalker 실행 중 오류 발생:\nC:\\secret\\path")):
            contact = self.create()
            body = self.wait_contact(contact["id"], "error")
        self.assertEqual(body["error"], session_manager._GENERIC_PREP_ERROR)   # 경로·로그는 화면·디스크에 없다

    def test_success_without_files_is_an_error_not_stuck(self):
        with mock.patch.object(session_manager, "generate_idle_videos", return_value=[]):
            contact = self.create()
            body = self.wait_contact(contact["id"], "error")
        self.assertEqual(body["error"], session_manager._GENERIC_PREP_ERROR)

    def test_call_racing_contact_delete_is_refused(self):
        contact = self.create()
        self.wait_contact(contact["id"], "ready")
        c = self.store.get_contact(self.guest.id, contact["id"])
        server.manager.delete_contact(self.guest.id, contact["id"])
        with mock.patch.object(self.store, "get_contact", return_value=c):   # 지우기 전에 읽어 둔 연락처로 걸기
            with self.assertRaises(session_manager.ContactNotFound):
                server.manager.start_call(self.guest.id, contact["id"])
        self.assertEqual([s for s in server.manager._sessions.values() if s.contact_id == contact["id"]], [])

    def test_upload_racing_delete_all_does_not_resurrect(self):
        def save_then_wipe(data, dst, *a, **k):   # 사진을 쓰는 동안 다른 탭에서 "모든 데이터 지우기"
            server.manager.delete_guest(self.guest.id)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(data)

        with mock.patch.object(session_manager, "prepare_source_image", side_effect=save_then_wipe):
            r = self.client.post("/api/contacts", files=FILES, data={"name": "엄마"})
        self.assertEqual(r.status_code, 401)
        self.assertFalse(os.path.exists(self.guest.dir))
        self.assertEqual(self.idle_calls, 0)                      # 준비를 시작하지 않았다

    def test_upload_racing_delete_all_without_folder_is_401(self):
        def wipe_then_fail(data, dst, *a, **k):   # 진짜 정규화처럼 폴더를 만들지 않고 쓰다가 실패
            server.manager.delete_guest(self.guest.id)
            raise FileNotFoundError(dst)

        with mock.patch.object(session_manager, "prepare_source_image", side_effect=wipe_then_fail):
            r = self.client.post("/api/contacts", files=FILES, data={"name": "엄마"})
        self.assertEqual(r.status_code, 401)
        self.assertFalse(os.path.exists(self.guest.dir))

    def test_delete_contact_drops_its_sessions(self):
        contact = self.create()
        self.wait_contact(contact["id"], "ready")
        sid = self.client.post(f"/api/contacts/{contact['id']}/call").json()["session_id"]
        c = self.store.get_contact(self.guest.id, contact["id"])
        self.assertEqual(self.client.delete(f"/api/contacts/{contact['id']}").status_code, 200)
        self.assertFalse(os.path.exists(c.dir))
        self.assertEqual(self.client.get(f"/api/session/{sid}").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/contacts/{contact['id']}").status_code, 404)


class MessageTests(TempDirCase):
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
        """폴링 없이 SessionManager 리스너 → WS 로 job_stage(llm·tts·video) → job_segment ×2 → job_complete 순서."""
        stages = []
        texts = ["반가워.", "잘 지냈어?"]
        status_in_flight = {}

        def fake_run_turn(*, on_stage, on_segment, turn_id, **_):
            for st in (STAGE_LLM, STAGE_TTS, STAGE_VIDEO):
                on_stage(st, None if st == STAGE_LLM else " ".join(texts))
                stages.append(st)
            segs = [Segment(i, t, f"response_{turn_id}_{i:02d}.wav", f"response_{turn_id}_{i:02d}.mp4")
                    for i, t in enumerate(texts)]
            on_segment(segs[0])
            # 첫 조각 뒤 진행 중 상태 조회 — 지금까지 준비된 조각이 보여야 한다
            status_in_flight.update(self.client.get(f"/api/status/{SID}/{turn_id}").json())
            on_segment(segs[1])
            return TurnResult(" ".join(texts), segs)

        session = self.add_session(server.manager)
        with mock.patch.object(session_manager, "run_turn", side_effect=fake_run_turn), \
                self.client as client, client.websocket_connect(f"/ws/{SID}") as ws:
            r = client.post("/api/message", json={"session_id": SID, "text": " 안녕 "})
            self.assertEqual(r.status_code, 200)
            job_id = r.json()["job_id"]
            msgs = [ws.receive_json() for _ in range(6)]
            done_status = client.get(f"/api/status/{SID}/{job_id}").json()
        self.assertEqual([m["type"] for m in msgs], ["job_stage"] * 3 + ["job_segment"] * 2 + ["job_complete"])
        self.assertEqual([m.get("stage") for m in msgs[:3]], [STAGE_LLM, STAGE_TTS, STAGE_VIDEO])
        self.assertEqual(msgs[1]["response_text"], "반가워. 잘 지냈어?")      # TTS 단계에서 전문 선표시
        for i, m in enumerate(msgs[3:5]):
            self.assertEqual(m["job_id"], job_id)
            self.assertEqual(m["index"], i)
            self.assertEqual(m["text"], texts[i])
            self.assertEqual(m["video_url"], f"/media/{SID}/response_{job_id}_{i:02d}.mp4")
            self.assertEqual(m["audio_url"], f"/media/{SID}/response_{job_id}_{i:02d}.wav")
        msg = msgs[5]
        self.assertEqual((msg["job_id"], msg["status"]), (job_id, "done"))
        self.assertEqual(msg["response_text"], "반가워. 잘 지냈어?")
        self.assertEqual([s["video_url"] for s in msg["segments"]],
                         [f"/media/{SID}/response_{job_id}_{i:02d}.mp4" for i in range(2)])
        self.assertNotIn("video_url", msg)                                   # 최상위 단일 영상은 없다
        self.assertNotIn("audio_url", msg)
        self.assertEqual(stages, [STAGE_LLM, STAGE_TTS, STAGE_VIDEO])
        self.assertEqual(session.conversation_history,
                         [{"role": "user", "content": "안녕"}, {"role": "assistant", "content": "반가워. 잘 지냈어?"}])
        self.assertEqual(status_in_flight["status"], "processing")
        self.assertEqual([s["index"] for s in status_in_flight["segments"]], [0])   # 진행 중: 지금까지 조각
        self.assertEqual(done_status["status"], "done")
        self.assertEqual(len(done_status["segments"]), 2)

    def _run_with_result(self, run_turn_impl):
        """_run_pipeline 을 run_turn 대체 구현으로 직접 돌려 (session, job) 을 돌려준다."""
        session = self.add_session(server.manager)
        job = Job(job_id="j1")
        session.jobs["j1"] = job
        session.conversation_history.append({"role": "user", "content": "안녕"})
        with mock.patch.object(session_manager, "run_turn", side_effect=run_turn_impl):
            server.manager._run_pipeline(session, job)
        return session, job

    def test_partial_result_rewrites_assistant_history_to_delivered_text(self):
        def partial(*, on_stage, on_segment, **_):
            on_stage(STAGE_TTS, "첫째. 둘째.")                # 전문이 먼저 history 에 들어간다
            seg = Segment(0, "첫째.", "response_j1_00.wav", "response_j1_00.mp4")
            on_segment(seg)
            return TurnResult("첫째.", [seg])               # 둘째 조각은 실패로 빠짐

        session, job = self._run_with_result(partial)
        self.assertEqual(job.status, "done")
        self.assertEqual(job.response_text, "첫째.")
        self.assertEqual(session.conversation_history[-1], {"role": "assistant", "content": "첫째."})
        self.assertEqual(len(session.conversation_history), 2)

    def test_result_without_segments_is_error_and_rolled_back(self):
        def empty(*, on_stage, **_):
            on_stage(STAGE_TTS, "답")
            return TurnResult("", [])

        with self.assertLogs("session_manager", "ERROR"):
            session, job = self._run_with_result(empty)
        self.assertEqual(job.status, "error")
        self.assertTrue(job.error)
        self.assertNotIn("no segments", job.error)                           # 내부 사유는 노출 안 함
        self.assertEqual(session.conversation_history, [{"role": "user", "content": "안녕"}])   # 이 턴의 응답만 제거

    def test_job_listener_receives_segment_as_third_argument(self):
        calls = []

        def run(*, on_stage, on_segment, **_):
            on_stage(STAGE_LLM, None)
            seg = Segment(0, "안녕.", "response_j1_00.wav", "response_j1_00.mp4")
            on_segment(seg)
            return TurnResult("안녕.", [seg])

        server.manager.set_job_listener(lambda sid, job, seg: calls.append((job.status, seg)))
        self.addCleanup(server.manager.set_job_listener, None)
        self._run_with_result(run)
        self.assertEqual([c[1] is not None for c in calls], [False, True, False])   # stage, segment, complete
        self.assertEqual(calls[1][1]["video_filename"], "response_j1_00.mp4")
        self.assertEqual(calls[-1][0], "done")

    def test_unexpected_error_is_generic(self):
        session = self.add_session(server.manager)
        job = Job(job_id="j1")
        session.jobs["j1"] = job
        with mock.patch.object(session_manager, "run_turn", side_effect=RuntimeError("C:\\secret\\path")), \
                self.assertLogs("session_manager", "ERROR"):
            server.manager._run_pipeline(session, job)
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
        self.assertEqual((job.status, job.error), ("error", "음성 합성 실패"))
        self.assertEqual(session.conversation_history, [earlier])    # 이 턴의 user·assistant 만 제거


class EndCallTests(TempDirCase):
    """통화 끊기 POST /api/session/{sid}/end — 진행 중·대기 중 턴의 남은 조각을 만들지 않는다. 세션은 남는다."""

    TEXT = "첫 번째 문장이에요. 두 번째 문장이에요. 세 번째 문장도 있어요."

    def hang_up(self):
        self.assertEqual(self.client.post(f"/api/session/{SID}/end").status_code, 200)

    def run_turn_with(self, tts=None, video=None):
        """진짜 run_turn(LLM·TTS·영상만 가짜)으로 submit_message → _run_pipeline 을 이 스레드에서 돌린다."""
        session = self.add_session(server.manager)
        mgr = server.manager
        with mock.patch.object(pipeline, "generate_response", return_value=self.TEXT), \
                mock.patch.object(pipeline, "synthesize_voice", side_effect=tts) as tts_mock, \
                mock.patch.object(pipeline, "animate_avatar", side_effect=video) as video_mock, \
                mock.patch.object(mgr._gpu, "submit", side_effect=lambda fn, *a: fn(*a)):
            job_id = mgr.submit_message(SID, "안녕")
        return session, session.jobs[job_id], tts_mock, video_mock

    def test_owner_only_404_idempotent_and_session_is_kept(self):
        session = self.add_session(server.manager)
        session.jobs["a1"] = Job(job_id="a1", status="processing")
        session.jobs["a2"] = Job(job_id="a2")                                # 대기 중
        session.jobs["d1"] = Job(job_id="d1", status="done")
        other = self.client_for(self.store.create_guest().id)
        for client, sid in ((other, SID), (self.client_for(None), SID), (self.client, "ffffffffffff")):
            with self.subTest(sid=sid):
                self.assertEqual(client.post(f"/api/session/{sid}/end").status_code, 404)
        r = self.client.post(f"/api/session/{SID}/end", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(any(j.cancelled for j in session.jobs.values()))   # 남의·교차 사이트 요청은 아무것도 바꾸지 않는다
        for _ in range(2):                                                   # 두 번 불러도 같다
            r = self.client.post(f"/api/session/{SID}/end")
            self.assertEqual((r.status_code, r.json()), (200, {"ok": True}))
        self.assertEqual({k: j.cancelled for k, j in session.jobs.items()}, {"a1": True, "a2": True, "d1": False})
        self.assertIs(server.manager.get_session(SID), session)              # 세션·폴더는 남는다
        self.assertTrue(os.path.isdir(session.session_dir))
        self.add_session(server.manager, "aaaaaaaaaaaa")                     # 턴이 없는 세션도 200
        self.assertEqual(self.client.post("/api/session/aaaaaaaaaaaa/end").status_code, 200)

    def test_hang_up_during_first_video_is_done_with_delivered_segment_only(self):
        parts = pipeline.split_segments(self.TEXT)
        self.assertGreaterEqual(len(parts), 2)

        def video(src, wav, output_path):
            if output_path.endswith("_00.mp4"):
                self.hang_up()            # 첫 영상을 만드는 중에 끊음 — 이 조각은 끝까지 만들어 내보낸다

        session, job, _, video_mock = self.run_turn_with(video=video)
        self.assertEqual(job.status, "done")
        self.assertEqual([s["index"] for s in job.segments], [0])
        self.assertEqual(job.response_text, parts[0])
        self.assertEqual(video_mock.call_count, 1)                           # 다음 조각 영상은 만들지 않았다
        self.assertEqual(session.conversation_history,
                         [{"role": "user", "content": "안녕"}, {"role": "assistant", "content": parts[0]}])

    def test_hang_up_before_first_segment_is_error_and_rolled_back(self):
        def tts(text, ref, out):
            if out.endswith("_00.wav"):
                self.hang_up()            # 첫 음성을 만드는 중에 끊음

        with self.assertLogs("session_manager", "ERROR"):
            session, job, tts_mock, video_mock = self.run_turn_with(tts=tts)
        self.assertEqual(job.status, "error")
        self.assertEqual(job.segments, [])
        video_mock.assert_not_called()
        self.assertEqual(tts_mock.call_count, 1)                             # 다음 조각 음성도 만들지 않았다
        self.assertEqual(session.conversation_history, [])                   # 이 턴의 user·assistant 모두 되돌림

    def test_queued_turn_cancelled_before_start_skips_llm(self):
        session = self.add_session(server.manager)
        mgr = server.manager
        queued = []
        with mock.patch.object(mgr._gpu, "submit", side_effect=lambda fn, *a: queued.append((fn, a))):
            job_id = mgr.submit_message(SID, "안녕")
        self.hang_up()
        with mock.patch.object(pipeline, "generate_response") as llm, self.assertLogs("session_manager", "ERROR"):
            fn, args = queued[0]
            fn(*args)
        llm.assert_not_called()
        self.assertEqual(session.jobs[job_id].status, "error")
        self.assertEqual(session.conversation_history, [])

    def test_system_exit_in_tts_thread_ends_the_job_in_error(self):
        def tts(text, ref, out):
            raise SystemExit(1)           # 라이브러리 안의 sys.exit — 작업이 processing 에 갇히면 안 된다

        with self.assertLogs("session_manager", "ERROR"):
            session, job, _, _ = self.run_turn_with(tts=tts)
        self.assertEqual((job.status, job.error), ("error", session_manager._GENERIC_ERROR))
        self.assertEqual(session.conversation_history, [])


class CleanupTests(TempDirCase):
    def test_ttl_uses_last_active_and_spares_active_jobs(self):
        mgr = SessionManager(store=self.store)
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

    def test_get_session_touches_and_checks_owner(self):
        mgr = SessionManager(store=self.store)
        s = self.add_session(mgr, last_active=0.0)
        self.assertIsNone(mgr.get_session(SID, owner="x" * 32))
        self.assertEqual(s.last_active, 0.0)                 # 남의 조회는 활동이 아니다
        mgr.get_session(SID, owner=self.guest.id)
        self.assertGreater(s.last_active, 0.0)

    def test_expired_guests_are_removed_unless_in_a_call(self):
        mgr = SessionManager(store=self.store)
        busy = self.store.create_guest()
        self.add_session(mgr, guest_id=busy.id)
        later = time.time() + 10_000
        removed = mgr.cleanup_guests(ttl=100, now=later)
        self.assertIn(self.guest.id, removed)
        self.assertNotIn(busy.id, removed)
        self.assertIsNone(self.store.get_guest(self.guest.id))
        self.assertIsNotNone(self.store.get_guest(busy.id))


class IdleMigrationTests(TempDirCase):
    """예전 방식 idle(2개·잡음)을 가진 연락처 → 다음 통화 때 한 개짜리 루프로 한 번 다시 만든다 (LOG D31)."""

    def setUp(self):
        super().setUp()
        self.calls = []
        self.gate = threading.Event()
        self.gate.set()
        self.fail = None
        self.legacy = False   # True 면 예전 방식으로 폴백해 만든 것처럼 알린다
        unavailable = mock.patch.object(session_manager, "fast_render_unavailable", return_value=False)
        for p in (mock.patch.object(session_manager, "generate_idle_videos", side_effect=self.fake_idle),
                  mock.patch.object(session_manager, "FAST_RENDER", True),   # .env 설정과 무관하게
                  unavailable):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.wait_gpu)   # 목을 풀기 전에 큐를 비운다

    def fake_idle(self, src, out, count, on_video=None, fallback=True, legacy_paths=None):
        self.calls.append({"out": out, "count": count, "fallback": fallback})
        self.gate.wait(5)
        if self.fail is not None:
            raise self.fail
        paths = []
        for k in range(count):
            paths.append(os.path.join(out, f"idle_{k}.mp4"))
            self.write(paths[-1], b"legacy" if self.legacy else b"new")
            if self.legacy and legacy_paths is not None:
                legacy_paths.append(paths[-1])
            if on_video is not None:
                on_video(k + 1)
        return paths

    @staticmethod
    def write(path, data):
        with open(path, "wb") as f:
            f.write(data)

    def read(self, name):
        with open(os.path.join(self.contact.dir, name), "rb") as f:
            return f.read()

    def wait_gpu(self):
        server.manager._gpu.submit(lambda: None).result(timeout=10)   # 워커 하나 — 앞에 넣은 일이 다 끝났다

    def make_old_contact(self, state=guest_store.STATE_READY):
        c = self.store.new_contact(self.guest, "엄마")
        for name, data in (("source.jpg", b"jpg"), ("ref_audio.wav", b"voice"), ("idle_0.mp4", b"old0"),
                           ("idle_1.mp4", b"old1"), ("idle_0.wav", b"w"), ("idle_1.wav", b"w")):
            self.write(os.path.join(c.dir, name), data)
        c.state, c.persona_done = state, True
        c.idle_done = c.idle_total if state == guest_store.STATE_READY else 0
        self.store.save_contact(c)   # idle_version 은 기본값 1(예전 방식)
        self.contact = c
        return c

    def call(self):
        return server.manager.start_call(self.guest.id, self.contact.id)

    def test_old_contact_is_regenerated_and_swapped_in_on_the_next_call(self):
        c = self.make_old_contact()
        s = self.call()
        self.assertEqual(s.state, guest_store.STATE_PREPARING)              # 준비 화면 수 초
        self.wait_gpu()
        self.assertEqual(self.calls, [{"out": os.path.join(c.dir, ".idle_new"), "count": 1, "fallback": False}])
        self.assertEqual((c.state, c.idle_version, c.idle_total, c.idle_done),
                         (guest_store.STATE_READY, session_manager.IDLE_VERSION, 1, 1))
        self.assertEqual(self.read("idle_0.mp4"), b"new")
        self.assertEqual(sorted(n for n in os.listdir(c.dir) if "idle" in n), ["idle_0.mp4"])   # 남은 영상·wav·임시 폴더 없음
        state = self.client.get(f"/api/session/{s.session_id}").json()
        self.assertEqual((state["state"], state["idle_done"], state["idle_total"]), ("ready", 1, 1))
        idle = self.client.get(f"/api/idle/{s.session_id}").json()["idle_videos"]
        self.assertEqual(idle, [f"/media/{s.session_id}/idle_0.mp4"])
        self.assertEqual(self.client.get(idle[0]).content, b"new")
        self.assertEqual(GuestStore(self.store.root).get_contact(self.guest.id, c.id).idle_version,
                         session_manager.IDLE_VERSION)                       # 디스크에도 새 판
        again = self.call()                                                  # 다음 통화는 바로 ready
        self.assertEqual(again.state, guest_store.STATE_READY)
        self.assertEqual(len(self.calls), 1)

    def test_failed_regeneration_keeps_the_old_idle_and_the_call_proceeds(self):
        c = self.make_old_contact()
        self.fail = RuntimeError("cuda oom")
        with self.assertLogs("session_manager", "ERROR"):
            s = self.call()
            self.wait_gpu()
        self.assertEqual((c.state, c.idle_version), (guest_store.STATE_READY, 1))   # 판은 그대로
        self.assertEqual(s.state, guest_store.STATE_READY)
        self.assertEqual(s.idle_videos, [os.path.join(c.dir, "idle_0.mp4")])
        self.assertEqual(self.read("idle_0.mp4"), b"old0")
        self.assertFalse(os.path.exists(os.path.join(c.dir, ".idle_new")))
        self.fail = None
        self.call()                                                          # 다음 통화 때 다시 시도
        self.wait_gpu()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(c.idle_version, session_manager.IDLE_VERSION)

    def test_swap_failure_after_generation_keeps_the_old_idle(self):
        c = self.make_old_contact()
        with mock.patch.object(session_manager, "generate_idle_videos",
                               return_value=[os.path.join(c.dir, ".idle_new", "missing.mp4")]), \
                self.assertLogs("session_manager", "ERROR"):
            s = self.call()
            self.wait_gpu()
        self.assertEqual((c.state, c.idle_version, s.state), (guest_store.STATE_READY, 1, guest_store.STATE_READY))
        self.assertEqual(self.read("idle_0.mp4"), b"old0")

    def test_restart_during_regeneration_leaves_the_old_idle_usable(self):
        c = self.make_old_contact()
        self.gate.clear()
        self.call()
        fresh = GuestStore(self.store.root).get_contact(self.guest.id, c.id)   # 만드는 도중 죽고 다시 켬
        self.gate.set()
        self.assertEqual((fresh.state, fresh.idle_version), (guest_store.STATE_READY, 1))
        self.assertTrue(fresh.idle_ready())

    def test_two_quick_calls_regenerate_only_once(self):
        c = self.make_old_contact()
        self.gate.clear()
        s1, s2 = self.call(), self.call()
        self.assertEqual((s1.state, s2.state), (guest_store.STATE_PREPARING, guest_store.STATE_PREPARING))
        self.gate.set()
        self.wait_gpu()
        self.assertEqual(len(self.calls), 1)
        for s in (s1, s2):
            self.assertEqual(s.state, guest_store.STATE_READY)
            self.assertEqual(s.idle_videos, [os.path.join(c.dir, "idle_0.mp4")])

    def test_failed_old_contact_retry_records_the_new_version_and_removes_leftovers(self):
        c = self.make_old_contact(state=guest_store.STATE_ERROR)
        self.call()
        self.wait_gpu()
        self.assertEqual(self.calls[0]["out"], c.dir)       # 실패한 연락처는 그 자리에서 다시 만든다(예전 것이 없으니)
        self.assertTrue(self.calls[0]["fallback"])
        self.assertEqual((c.state, c.idle_version), (guest_store.STATE_READY, session_manager.IDLE_VERSION))
        self.assertEqual(sorted(n for n in os.listdir(c.dir) if "idle" in n), ["idle_0.mp4"])

    def test_fallback_made_idle_keeps_version_1_and_is_retried_once_on_the_next_call(self):
        """_prepare_idle(새 연락처·실패 재시도 공통)이 예전 방식으로 폴백하면 판 1 — 그 통화 안에서는 다시 만들지 않는다."""
        c = self.make_old_contact(state=guest_store.STATE_ERROR)
        self.legacy = True
        s = self.call()
        self.wait_gpu()
        self.assertEqual((c.state, c.idle_version, s.state), (guest_store.STATE_READY, 1, guest_store.STATE_READY))
        self.assertEqual(len(self.calls), 1)                 # 같은 통화에서 이행이 따라 돌지 않는다(반복 없음)
        self.assertEqual(GuestStore(self.store.root).get_contact(self.guest.id, c.id).idle_version, 1)
        self.legacy = False
        self.call()                                          # 다음 통화 — 기존 이행 경로로 한 번
        self.wait_gpu()
        self.assertEqual(self.calls[1]["fallback"], False)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual((c.idle_version, self.read("idle_0.mp4")), (session_manager.IDLE_VERSION, b"new"))

    def test_fast_render_off_records_version_1_without_retrying_every_call(self):
        c = self.make_old_contact()
        with mock.patch.object(session_manager, "FAST_RENDER", False):
            for _ in range(2):
                self.assertEqual(self.call().state, guest_store.STATE_READY)
            self.wait_gpu()
        self.assertEqual((self.calls, c.idle_version), ([], 1))
        self.call()                                          # 고속 경로를 다시 켜면 다음 통화 때 이행
        self.wait_gpu()
        self.assertEqual((len(self.calls), c.idle_version), (1, session_manager.IDLE_VERSION))

    def test_migration_stops_after_two_failures_and_the_counter_resets_on_success(self):
        c = self.make_old_contact()
        self.fail = RuntimeError("paste_rect: 얼굴이 사진 가장자리")
        with self.assertLogs("session_manager", "ERROR"):
            self.call()
            self.wait_gpu()
        self.assertEqual(c.idle_migrate_failures, 1)
        with self.assertLogs("session_manager", "WARNING") as logs:
            self.call()
            self.wait_gpu()
        self.assertEqual(sum("gave up" in r.getMessage() for r in logs.records if r.levelname == "WARNING"), 1)
        with self.assertNoLogs("session_manager", "WARNING"):          # 상한 — 더 시도하지 않고 바로 ready
            self.assertEqual(self.call().state, guest_store.STATE_READY)
            self.wait_gpu()
        self.assertEqual((len(self.calls), c.idle_version), (2, 1))
        self.assertEqual(GuestStore(self.store.root).get_contact(self.guest.id, c.id).idle_migrate_failures, 2)
        c.idle_migrate_failures, self.fail = 1, None                      # 한 번 실패한 뒤 성공하면 처음부터
        self.call()
        self.wait_gpu()
        self.assertEqual((c.idle_version, c.idle_migrate_failures), (session_manager.IDLE_VERSION, 0))

    def test_globally_unavailable_fast_path_skips_migration_without_counting(self):
        c = self.make_old_contact()
        session_manager.fast_render_unavailable.return_value = True   # 이미 불러온 모듈에 keypoint_transformation 없음
        self.assertEqual(self.call().state, guest_store.STATE_READY)
        self.wait_gpu()
        self.assertEqual((self.calls, c.idle_migrate_failures), ([], 0))
        # 통화를 걸 때는 몰랐고(아직 import 전) 시도하다 알게 된 경우도 세지 않는다
        session_manager.fast_render_unavailable.side_effect = [False, True]
        self.fail = AvatarError("고속 렌더 경로를 쓸 수 없어 idle 루프를 만들지 못했어요")
        with self.assertLogs("session_manager", "ERROR"):
            self.call()
            self.wait_gpu()
        self.assertEqual((len(self.calls), c.idle_migrate_failures, c.idle_version), (1, 0, 1))

    def test_new_contacts_are_not_migrated(self):
        c = self.make_old_contact()
        c.idle_version = session_manager.IDLE_VERSION
        self.assertEqual(self.call().state, guest_store.STATE_READY)
        self.wait_gpu()
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

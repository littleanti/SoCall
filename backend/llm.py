"""
Gemini LLM 클라이언트 — 서버 키 풀 + 장애 시 로테이션 (TRD §4, LOG D22).

- REST(generateContent)를 requests 로 직접 호출한다. 상태 코드를 정확히 분류해야
  "다음 키로 넘길지" 판단할 수 있고, LangChain 의존성(핀 고정 스택 압력)과
  프롬프트 템플릿의 `{}` 오해석을 함께 없앤다.
- 키는 `x-goog-api-key` 헤더로만 보낸다. URL 쿼리(?key=)에 넣으면 requests 예외 메시지에
  URL 이 찍혀 키가 로그·job.error 로 샐 수 있다.
- 로그·예외 메시지에는 키 순번(#n)과 오류 분류만 남긴다(키·프롬프트·응답 금지, NFR-3/DR-7).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass

import requests

from config import (
    GEMINI_API_KEYS, GEMINI_MODEL, GEMINI_TIMEOUT_S, GEMINI_KEY_COOLDOWN_S,
    GEMINI_THINKING_BUDGET, LLM_TEMPERATURE,
)

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"

# 실패 종류별 쿨다운(초). rate_limit 은 서버가 준 retryDelay 와 설정값 중 큰 값을 쓴다.
_COOLDOWN = {"timeout": 10.0, "server": 5.0, "network": 5.0, "empty": 2.0}


class LLMError(Exception):
    """사용자에게 그대로 보여도 되는 LLM 오류(키·프롬프트·응답 미포함)."""


@dataclass
class _KeyState:
    index: int            # 1부터 시작하는 표시용 순번 (로그에는 이것만 남긴다)
    key: str
    cooldown_until: float = 0.0
    disabled: bool = False


class GeminiKeyPool:
    """여러 API 키를 돌려 쓰는 스레드 안전 풀.

    지금 잘 되는 키를 계속 쓰고(sticky), 실패하면 그 키에 쿨다운을 걸고 다음 키로 넘어간다.
    인증 오류 키는 프로세스가 끝날 때까지 비활성화한다.
    """

    def __init__(self, keys: list[str], cooldown_s: float = 60.0, clock=time.monotonic):
        self._states = [_KeyState(i + 1, k) for i, k in enumerate(keys)]
        self._cooldown_s = cooldown_s
        self._clock = clock
        self._current = 0
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._states)

    def candidates(self) -> list[_KeyState]:
        """이번 요청에서 시도할 키 순서. 현재 키부터 링 순서, 쿨다운 중인 키는 뒤로(만료 빠른 순)."""
        with self._lock:
            now = self._clock()
            n = len(self._states)
            ring = [self._states[(self._current + i) % n] for i in range(n)]
            live = [s for s in ring if not s.disabled]
            ready = [s for s in live if s.cooldown_until <= now]
            cooling = sorted((s for s in live if s.cooldown_until > now), key=lambda s: s.cooldown_until)
            return ready + cooling

    def report_success(self, state: _KeyState) -> None:
        with self._lock:
            state.cooldown_until = 0.0
            self._current = state.index - 1

    def report_failure(self, state: _KeyState, kind: str, retry_after: float | None = None) -> None:
        with self._lock:
            if kind == "auth":
                state.disabled = True
            elif kind == "rate_limit":
                state.cooldown_until = self._clock() + max(retry_after or 0.0, self._cooldown_s)
            else:
                state.cooldown_until = self._clock() + _COOLDOWN.get(kind, 5.0)
            if self._current == state.index - 1:
                self._current = state.index % len(self._states)

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for s in self._states if not s.disabled)


# ──────────────────────────────────────────────
# 응답/오류 해석
# ──────────────────────────────────────────────

class _Attempt(Exception):
    """한 키로 한 번 시도한 결과가 실패일 때. kind 로 로테이션 여부를 정한다."""

    def __init__(self, kind: str, retry_after: float | None = None, message: str = ""):
        super().__init__(kind)
        self.kind = kind
        self.retry_after = retry_after
        self.message = message


# 같은 요청을 다른 키로 다시 보내도 결과가 같은 실패 — 즉시 중단한다.
_FATAL_KINDS = {"bad_request", "blocked", "not_found"}


def _parse_retry_delay(payload: dict) -> float | None:
    """google.rpc.RetryInfo 의 retryDelay("30s"/"1.5s")를 초로 읽는다."""
    for d in (payload.get("error") or {}).get("details") or []:
        delay = d.get("retryDelay") if isinstance(d, dict) else None
        if isinstance(delay, str):
            m = re.match(r"^\s*([\d.]+)s\s*$", delay)
            if m:
                return float(m.group(1))
    return None


def classify_http_error(status: int, payload: dict) -> _Attempt:
    """HTTP 오류 응답을 로테이션 판단용 분류로 바꾼다."""
    err = payload.get("error") or {}
    text = f"{err.get('status', '')} {err.get('message', '')}".lower()
    reasons = " ".join(
        str(d.get("reason", "")) for d in err.get("details") or [] if isinstance(d, dict)
    ).upper()
    if status == 429:
        return _Attempt("rate_limit", _parse_retry_delay(payload))
    if status in (401, 403) or "API_KEY_INVALID" in reasons or "api key not valid" in text \
            or "api key expired" in text:
        return _Attempt("auth")
    if status == 404:
        return _Attempt("not_found")
    if status >= 500:
        return _Attempt("server")
    return _Attempt("bad_request")


def extract_text(payload: dict) -> str:
    """generateContent 응답에서 답변 텍스트를 꺼낸다. 차단·빈 응답은 _Attempt 로 던진다."""
    block = (payload.get("promptFeedback") or {}).get("blockReason")
    candidates = payload.get("candidates") or []
    if block or not candidates:
        if block:
            raise _Attempt("blocked")
        raise _Attempt("empty")
    cand = candidates[0]
    if cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
        raise _Attempt("blocked")
    parts = (cand.get("content") or {}).get("parts") or []
    # thought=true 파트는 모델의 추론 흔적 — 답변에 넣지 않는다.
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
    text = strip_reasoning(text)
    if not text:
        raise _Attempt("empty")
    return text


def strip_reasoning(text: str) -> str:
    """혹시 섞여 나온 <think>…</think> 흔적을 지운다."""
    text = re.sub(r"<(think|thinking)>[\s\S]*?</\1>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<(?:think|thinking)>[\s\S]*$", "", text, flags=re.IGNORECASE)
    return text.strip()


def build_contents(messages: list[dict]) -> list[dict]:
    """[{role: user|assistant|model, content|text}] → Gemini contents.

    - 연속된 같은 역할은 하나로 합친다(직전 작업이 실패해 user 가 두 번 남은 경우 등).
    - 맨 앞의 model 턴은 버린다(대화는 user 로 시작해야 한다).
    """
    contents: list[dict] = []
    for m in messages:
        role = "model" if m.get("role") in ("assistant", "model") else "user"
        text = str(m.get("content", m.get("text", "")) or "").strip()
        if not text:
            continue
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"][0]["text"] += "\n" + text
        else:
            contents.append({"role": role, "parts": [{"text": text}]})
    while contents and contents[0]["role"] == "model":
        contents.pop(0)
    return contents


_USER_MESSAGES = {
    "rate_limit": "지금은 대화 요청이 많아 답변을 만들지 못했어요. 잠시 후 다시 말씀해 주세요.",
    "timeout": "답변이 늦어지고 있어요. 잠시 후 다시 말씀해 주세요.",
    "server": "답변 서버가 잠시 불안정해요. 잠시 후 다시 말씀해 주세요.",
    "network": "답변 서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.",
    "auth": "서버의 Gemini API 키가 모두 유효하지 않아요. 관리자에게 알려 주세요.",
    "empty": "답변이 비어 있어요. 다시 말씀해 주세요.",
    "blocked": "이 내용에는 답할 수 없어요. 다른 이야기를 해 주세요.",
    "bad_request": "답변 요청을 처리하지 못했어요. 다시 말씀해 주세요.",
    "not_found": f"Gemini 모델({GEMINI_MODEL})을 찾을 수 없어요. 서버 설정을 확인해 주세요.",
}


# ──────────────────────────────────────────────
# 클라이언트
# ──────────────────────────────────────────────

class GeminiClient:
    def __init__(self, pool: GeminiKeyPool, model: str = GEMINI_MODEL, session: requests.Session | None = None):
        self.pool = pool
        self.model = model
        self._http = session or requests.Session()

    def generate(
        self,
        system: str,
        messages: list[dict],
        *,
        json_mode: bool = False,
        max_output_tokens: int = 512,
        temperature: float = LLM_TEMPERATURE,
        timeout: float = GEMINI_TIMEOUT_S,
    ) -> str:
        """대화(messages)에 대한 답변 텍스트. 실패하면 키를 돌려 가며 재시도하고, 끝내 안 되면 LLMError."""
        if len(self.pool) == 0:
            raise LLMError("서버에 Gemini API 키가 설정되지 않았어요 (backend/.env 의 GEMINI_API_KEYS).")
        contents = build_contents(messages)
        if not contents:
            raise LLMError("보낼 메시지가 비어 있어요.")

        gen_cfg: dict = {"temperature": temperature, "maxOutputTokens": max_output_tokens}
        if GEMINI_THINKING_BUDGET is not None:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": GEMINI_THINKING_BUDGET}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        body = {"contents": contents, "generationConfig": gen_cfg}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}

        last_kind = "server"
        for state in self.pool.candidates():
            try:
                text = self._attempt(state, body, timeout)
            except _Attempt as a:
                last_kind = a.kind
                if a.kind in _FATAL_KINDS:
                    logger.warning("gemini key #%d %s (중단)", state.index, a.kind)
                    raise LLMError(_USER_MESSAGES[a.kind]) from None
                self.pool.report_failure(state, a.kind, a.retry_after)
                logger.warning("gemini key #%d %s → 다음 키로 로테이션", state.index, a.kind)
                continue
            self.pool.report_success(state)
            return text
        if self.pool.active_count() == 0:
            last_kind = "auth"
        raise LLMError(_USER_MESSAGES.get(last_kind, _USER_MESSAGES["server"]))

    def _attempt(self, state: _KeyState, body: dict, timeout: float) -> str:
        url = f"{GEMINI_API_BASE}/models/{self.model}:generateContent"
        try:
            resp = self._http.post(
                url, json=body, timeout=(min(10.0, timeout), timeout),
                headers={"x-goog-api-key": state.key, "Content-Type": "application/json"},
            )
        except requests.Timeout:
            raise _Attempt("timeout") from None
        except requests.RequestException:
            raise _Attempt("network") from None
        try:
            payload = resp.json()
        except ValueError:
            payload = {}
        if resp.status_code != 200:
            raise classify_http_error(resp.status_code, payload if isinstance(payload, dict) else {})
        return extract_text(payload if isinstance(payload, dict) else {})


_client: GeminiClient | None = None
_client_lock = threading.Lock()


def get_client() -> GeminiClient:
    """설정(.env)의 키 풀로 만든 프로세스 싱글턴."""
    global _client
    with _client_lock:
        if _client is None:
            _client = GeminiClient(GeminiKeyPool(GEMINI_API_KEYS, GEMINI_KEY_COOLDOWN_S))
        return _client

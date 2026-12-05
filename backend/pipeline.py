"""
한 턴 파이프라인 — LLM(Gemini) → [문장 조각마다] TTS(XTTS v2) → 토킹헤드(SadTalker) (TRD §3.2).

응답을 문장 조각으로 나눠 조각마다 음성 → 영상을 만들고, 끝나는 대로 on_segment 로 먼저 내보낸다(LOG D30) —
첫 말이 응답 전체가 아니라 첫 조각 뒤에 나온다. 다음 조각의 TTS 는 앞 조각 영상을 만드는 동안 별 스레드에서 미리 돈다.

이 모듈은 UI·웹 프레임워크에 의존하지 않는다. 실패는 예외(LLMError·TTSError·AvatarError)로
올리고 세션 계층(session_manager)이 job.error 로 바꾼다. 각 단계의 실제 구현은
llm.py · tts.py · avatar.py 에 있다(LOG D23 모듈 분리).
"""

from __future__ import annotations

import logging
import os
import queue
import re
import threading
from dataclasses import dataclass, field
from typing import Callable

from avatar import AvatarError, animate_avatar, generate_idle_videos  # noqa: F401 (재노출)
from llm import LLMError, get_client  # noqa: F401 (재노출)
from tts import TTSError, synthesize_voice  # noqa: F401 (재노출)

logger = logging.getLogger(__name__)

HISTORY_TURNS = 10  # 문맥으로 보내는 최근 메시지 수 (FR-5)

# 문장 조각 (LOG D30). 시간 모델(2026-12-05 실측, 실제 run_turn 3회 × 4조각): 조각 음성은 1.0 + 0.125×글자수 초쯤이고
# (XTTS 는 짧은 글도 1초 남짓 말한다 — 26자를 19+7자로 나누면 4.3~5.0초가 5.7초가 됐다), 조각은 앞 조각이 준비되고
# 자기 음성 길이의 1.22배 뒤에 준비된다(첫 조각은 LLM 답 뒤 1.28배). 그래서 조각 k 앞의 틈 ≈ 1.22×음성(k) − 음성(k−1) 초이고,
# 조각을 하나 늘릴 때마다 말이 끝나는 시각이 1.22초쯤 늦어진다 — 문장은 그보다 긴 틈을 피할 때만 끊는다.
SEGMENT_FIRST_MIN_CHARS = 12  # 첫 조각 최소 — 다음 문장을 붙이면 SEGMENT_FIRST_MAX_CHARS 를 넘는 짧은 첫 문장(들)만 홀로 낸다
SEGMENT_FIRST_MAX_CHARS = 24  # 첫 조각 최대 — 첫 말이 빨리 나오게(24자면 LLM 답 뒤 약 5.1초)
SEGMENT_MIN_CHARS = 12        # 둘째 조각부터 최소 — XTTS 는 짧은 글에서 불안정하고(7자 조각에 0.7초 침묵) 조각마다 1초쯤 음성이 붙는다
SEGMENT_MAX_CHARS = 40        # 조각 최대 — 끊을 자리가 없을 때만 넘는다
SEGMENT_AUDIO_S = (1.0, 0.125)  # 조각 음성 길이 ≈ 1.0 + 0.125×글자수 초 (위 실측, ±0.4초)
SEGMENT_READY_RATIO = 1.22       # 조각은 앞 조각이 준비되고 자기 음성 길이의 이 배수만큼 뒤에 준비된다 (위 실측 1.21~1.29)
SEGMENT_FIRST_READY_RATIO = 1.28  # 첫 조각은 LLM 답 뒤 자기 음성 길이의 이 배수만큼 뒤에 준비된다 (위 실측)
SEGMENT_FREE_GAP_S = 1.0       # 문장 사이 이만큼의 틈은 자연스럽다 — 넘는 초만 센다
SEGMENT_GAP_WEIGHT = 2.0       # 넘은 초²에 곱하는 값 — 조각 하나 늘리는 값(1.22초)과 견주어 틈이 2초 남짓일 때부터 끊는다
SEGMENT_CUT_PENALTY = {"sentence": 0.0, "comma": 0.3, "space": 0.6}   # 문장 중간 끊기 — 그 틈이 이만큼(초) 길게 들리고 끊는 값도 이만큼
TTS_AHEAD = 2                # 영상보다 앞서 만들어 둘 음성 조각 수
_LIMIT_COST = 100.0           # 길이 상한을 한 글자 넘을 때마다 치는 값 — 다른 비용보다 훨씬 커서 끊을 자리가 있으면 지킨다
_SPEAKABLE_RE = re.compile(r"[0-9A-Za-z가-힣]")
_CLOSERS = "\"'”’)]}」』》〉】）"   # 문장 끝·쉼표 뒤에 붙는 닫는 따옴표·괄호 — 떼고 끝 글자를 본다("좋아요!" · (그래요.))

# 단계 이름 — on_stage 콜백과 (D24) WS job_stage 가 같은 값을 쓴다.
STAGE_LLM = "llm"
STAGE_TTS = "tts"
STAGE_VIDEO = "video"


def generate_response(persona_prompt: str, conversation_history: list[dict]) -> str:
    """통화 응답을 생성한다.

    conversation_history 는 [{"role": "user"|"assistant", "content": str}] 이며 **마지막 항목이 지금
    사용자의 메시지**여야 한다(session_manager.submit_message 가 먼저 append). 예전 구현은 이
    메시지를 한 번 더 붙여 프롬프트에 두 번 들어갔다(LOG D22에서 수정).

    Raises:
        LLMError: 모든 키가 실패했거나 요청이 거부된 경우(사용자용 메시지).
    """
    recent = list(conversation_history or [])[-HISTORY_TURNS:]
    return get_client().generate(persona_prompt, recent, max_output_tokens=512)


def _words_and_cuts(text: str) -> tuple[list[str], list[str | None]]:
    """공백으로 나눈 낱말들과, 낱말 i 앞에서 끊을 때의 종류(sentence·comma·space — 끊을 수 없으면 None).

    소리 낼 글자가 없는 낱말(이모지·기호) 앞에서는 끊지 않는다 — 앞 낱말에 붙는다(맨 앞이면 뒤 낱말에 붙는다).
    따로 합성하면 빈 음성 대신 "네."가 나온다. 문장 끝 뒤의 이모지 다음도 문장 끝이다("고마워요! 😊 다음에").
    문장 끝·쉼표는 닫는 따옴표·괄호를 뗀 끝 글자로 보고, 전각 부호(。！？ · 、)도 같게 친다.
    """
    words: list[str] = []
    kinds: list[str | None] = []
    kind = None
    prev_end = 0
    seen_speakable = False
    for m in re.finditer(r"\S+", text):
        word = m.group()
        if words:
            prev = words[-1]
            tail = prev.rstrip(_CLOSERS)[-1:]   # 닫는 따옴표·괄호를 뗀 끝 글자 — 따옴표뿐이면 ""
            if ("\n" in text[prev_end:m.start()] or (tail and tail in ".!?…。！？")
                    or (kind == "sentence" and not _SPEAKABLE_RE.search(prev))):
                kind = "sentence"
            elif tail and tail in ",，、":
                kind = "comma"
            else:
                kind = "space"
        speakable = bool(_SPEAKABLE_RE.search(word))
        kinds.append(kind if seen_speakable and speakable else None)
        seen_speakable = seen_speakable or speakable
        words.append(word)
        prev_end = m.end()
    return words, kinds


def split_segments(text: str) -> list[str]:
    """응답을 조각으로 나눈다 — 첫 말은 빨리, 말 없는 틈은 짧게, 조각 수는 적게.

    낱말 사이(문장 끝 · 쉼표 뒤 · 띄어쓰기)에서만 끊고, 위 시간 모델로 매긴 비용(초)의 합이 가장 작은 나누기를 고른다
    (동적 계획법): 첫 조각이 준비되는 시간 + 조각마다 늘어나는 끝 시각(1.22초) + 끊는 자리마다 SEGMENT_CUT_PENALTY +
    SEGMENT_GAP_WEIGHT × max(0, 예측 틈 + SEGMENT_CUT_PENALTY − SEGMENT_FREE_GAP_S)².
    조각은 문장 끝에서 끝나거나 한 문장 안에서만 끊는다 — 문장 끝을 넘어 다음 문장 중간에서 끝나지 않는다.
    길이: 첫 조각 SEGMENT_FIRST_MIN_CHARS ~ SEGMENT_FIRST_MAX_CHARS, 둘째부터 SEGMENT_MIN_CHARS ~ SEGMENT_MAX_CHARS(상한은
    끊을 자리가 없을 때만 넘는다). 최소는 꼭 지키되 응답 전체가 짧으면 한 조각, 짧은 첫 문장(들)은 다음 문장을 붙이면
    첫 조각 상한을 넘을 때만 홀로 낸다. 조각을 공백으로 이으면 원문과 같은 말이 된다(공백·줄바꿈만 정리).
    소리 낼 글자가 없는 조각은 만들지 않는다.
    """
    words, kinds = _words_and_cuts(text or "")
    n = len(words)
    if n == 0:
        return []
    ends = [0]
    for w in words:
        ends.append(ends[-1] + len(w) + 1)

    def length(a: int, b: int) -> int:   # 낱말 a..b-1 을 공백으로 이은 글자수
        return ends[b] - ends[a] - 1

    points = [0] + [i for i in range(1, n) if kinds[i]] + [n]
    sentence_ends = [i for i in points[1:] if i == n or kinds[i] == "sentence"]
    sentence_start: dict[int, int] = {}   # 문장 중간 끊을 자리 → 그 문장의 시작
    next_end: dict[int, int] = {}         # 문장 끝 → 다음 문장 끝
    start = 0
    for p in points[1:]:
        if p == n or kinds[p] == "sentence":
            next_end[p] = next((e for e in sentence_ends if e > p), n)
            start = p
        else:
            sentence_start[p] = start
    starts: dict[int, list[int]] = {}   # b 에서 끝나는 조각의 시작 후보 — 상한 안쪽 + 바로 앞 끊을 자리(넘어도)
    for j, b in enumerate(points[1:], 1):
        starts[b] = [a for a in points[:j] if length(a, b) <= SEGMENT_MAX_CHARS] or [points[j - 1]]
    if 0 not in starts[n]:
        starts[n].insert(0, 0)                # 한 조각으로 말하기는 늘 가능하다

    def limit_cost(a: int, b: int) -> float | None:   # None = 만들 수 없는 조각
        if b in sentence_start and a < sentence_start[b]:
            return None                       # 문장 끝을 넘어 다음 문장 중간에서 끝난다
        c = length(a, b)
        if a == 0:
            if c < SEGMENT_FIRST_MIN_CHARS and b != n and not (
                    b in next_end and length(0, next_end[b]) > SEGMENT_FIRST_MAX_CHARS):
                return None                   # 짧은 첫 문장은 다음 문장을 붙일 수 없을 때만 홀로 낸다
            return _LIMIT_COST * max(0, c - SEGMENT_FIRST_MAX_CHARS)
        if c < SEGMENT_MIN_CHARS:
            return None
        return _LIMIT_COST * max(0, c - SEGMENT_MAX_CHARS)

    base, per_char = SEGMENT_AUDIO_S

    def audio(a: int, b: int) -> float:   # 조각 음성 길이(초) 예측
        return base + per_char * length(a, b)

    segment_cost = SEGMENT_READY_RATIO * base   # 조각 하나가 늦추는 끝 시각(초)
    best: dict[tuple[int, int], tuple[float, int]] = {}   # (조각 시작, 끝) → (여기까지 최소 비용, 앞 조각 시작)
    for b in points[1:]:
        for a in starts[b]:
            extra = limit_cost(a, b)
            if extra is None:
                continue
            if a == 0:
                best[(0, b)] = (extra + SEGMENT_FIRST_READY_RATIO * audio(0, b), -1)
                continue
            penalty = SEGMENT_CUT_PENALTY[kinds[a]]
            ready = SEGMENT_READY_RATIO * audio(a, b)
            for z in starts[a]:
                if (z, a) not in best:
                    continue
                gap = max(0.0, ready - audio(z, a))   # 앞 조각이 제때 시작했다고 보는 쪽(보수적)
                cost = (best[(z, a)][0] + extra + segment_cost + penalty
                        + SEGMENT_GAP_WEIGHT * max(0.0, gap + penalty - SEGMENT_FREE_GAP_S) ** 2)
                if (a, b) not in best or cost < best[(a, b)][0]:
                    best[(a, b)] = (cost, z)
    a = min((a for a in starts[n] if (a, n) in best), key=lambda a: best[(a, n)][0])
    cuts, b = [n], n
    while a >= 0:
        cuts.append(a)
        a, b = best[(a, b)][1], a
    cuts.reverse()
    return [" ".join(words[cuts[i]:cuts[i + 1]]) for i in range(len(cuts) - 1)]


@dataclass
class Segment:
    index: int
    text: str
    audio_filename: str
    video_filename: str


@dataclass
class TurnResult:
    response_text: str                       # 실제로 내보낸 말 — 중간에 실패했으면 내보낸 조각까지만
    segments: list[Segment] = field(default_factory=list)


def run_turn(
    *,
    persona_prompt: str,
    history: list[dict],
    ref_audio: str,
    source_image: str,
    out_dir: str,
    turn_id: str,
    on_stage: Callable[[str, str | None], None] | None = None,
    on_segment: Callable[[Segment], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> TurnResult:
    """한 턴을 실행해 out_dir 에 조각마다 response_<turn_id>_<nn>.wav / .mp4 를 만든다.

    on_stage(stage, response_text) 는 첫 조각의 각 단계에 들어갈 때 불린다 — STAGE_TTS 부터는 응답 전문이
    함께 온다(호출부가 대화 기록에 넣거나 화면에 먼저 보여 줄 수 있다).
    on_segment(segment) 는 조각 하나(음성 + 영상)가 준비될 때마다 불린다.
    should_stop() 이 참이면(session_manager: 통화 끊기 POST /api/session/{sid}/end, 연락처·게스트 삭제) 다음 조각을
    만들지 않고 끝낸다 — LLM 전·조각 음성마다·조각 영상마다 본다(이미 시작한 TTS·영상 하나는 끝까지 간다).

    첫 조각을 내보내기 전의 실패는 예외로 올린다. 그 뒤의 실패는 내보낸 조각까지를 응답으로 확정해 돌려준다
    (이미 들은 말을 되돌릴 수 없다 — 원인은 로그).
    """
    def stage(name: str, text: str | None = None) -> None:
        if on_stage is not None:
            on_stage(name, text)

    def stopped() -> bool:
        return should_stop is not None and should_stop()

    if stopped():   # 큐에서 기다리는 동안 끊겼다 — LLM·TTS 를 돌리지 않는다
        return TurnResult("", [])

    stage(STAGE_LLM)
    response_text = generate_response(persona_prompt, history)

    parts = split_segments(response_text) or [response_text]

    stage(STAGE_TTS, response_text)
    stop = threading.Event()
    ready: queue.Queue = queue.Queue(maxsize=TTS_AHEAD)

    def offer(item) -> None:   # 소비 쪽이 멈췄으면(stop) 기다리지 않고 버린다
        while not stop.is_set():
            try:
                ready.put(item, timeout=0.2)
                return
            except queue.Full:
                continue

    def produce() -> None:   # 조각 음성을 영상보다 앞서 만든다(같은 GPU, 다른 모델)
        try:
            for i, part in enumerate(parts):
                if stop.is_set() or stopped():   # 끊겼으면 끝 표시(None)만 보낸다 — 소비 쪽이 기다리고 있을 수 있다
                    break
                name = f"response_{turn_id}_{i:02d}.wav"
                synthesize_voice(part, ref_audio, os.path.join(out_dir, name))
                offer((i, part, name))
        except Exception as e:   # 소비 쪽에서 다시 올린다
            offer(e)
            return
        except BaseException as e:   # SystemExit 등 — 그대로 올리면 소비 쪽·session_manager 의 except Exception 을
            err = RuntimeError(f"TTS thread aborted: {type(e).__name__}: {e}")   # 지나쳐 작업이 processing 에 갇힌다
            err.__cause__ = e
            offer(err)
            return
        offer(None)

    segments: list[Segment] = []
    failure: Exception | None = None
    worker = threading.Thread(target=produce, name="tts-ahead", daemon=True)
    worker.start()
    try:
        while True:
            item = ready.get()
            if item is None:
                break
            if isinstance(item, BaseException):
                raise item
            if stopped():
                break
            i, part, audio_filename = item
            if not segments:
                stage(STAGE_VIDEO, response_text)
            video_filename = f"response_{turn_id}_{i:02d}.mp4"
            animate_avatar(source_image, os.path.join(out_dir, audio_filename),
                           output_path=os.path.join(out_dir, video_filename))
            segment = Segment(i, part, audio_filename, video_filename)
            segments.append(segment)
            if on_segment is not None:
                on_segment(segment)
    except Exception as e:
        failure = e
    finally:
        stop.set()
        worker.join()   # TTS 모델을 다음 턴과 겹쳐 쓰지 않게 끝까지 기다린다(조각 하나 분량)

    if failure is not None:
        if not segments:
            raise failure
        logger.error("turn %s failed after %d/%d segments: %s: %s", turn_id, len(segments), len(parts),
                     type(failure).__name__, str(failure)[-300:])
    if len(segments) < len(parts):
        response_text = " ".join(s.text for s in segments)
    return TurnResult(response_text, segments)

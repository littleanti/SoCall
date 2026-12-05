// 통화 화면 — 상태머신 조립 (TRD §5.4, WIREFRAMES §3).
//
// 준비: loading → preparing("전화 거는 중...") → ready | error, 세션 없음 → missing (LOG D24)
// 통화: IDLE ⇄ WAITING(llm → tts → video) → PLAYING → IDLE   (음성: LISTENING → WAITING → PLAYING → LISTENING)
// 응답은 문장 조각으로 온다(LOG D30): 첫 조각이 오면 바로 PLAYING — 조각마다 음성 디코드 + 영상 큐에 넣고,
// 완료(onDone)에서 말풍선을 실제 전달된 글로 맞춘 뒤 큐를 봉한다. 큐가 다 끝나면(onResponseEnded) IDLE.
// 끊기(종료 버튼·화면 이탈)는 POST /api/session/{sid}/end 로 서버의 응답 생성도 멈춘다(보내고 잊기, LOG D30 리뷰).
// 역할 분담:
// - hooks/useSessionSocket  WS 1개 — session_state·job_stage·job_segment·job_complete 를 각 훅에 나눠 준다
// - hooks/useSessionPrep    준비 상태(GET + WS + 2s 폴링)
// - hooks/useJobRunner      POST /api/message → 단계·조각·완료 (+ 폴링 안전망), busy 판단
// - hooks/useVoiceInput     Web Speech 반-이중 루프 (B1~B5)
// - hooks/useWebAudio       응답 음성 재생 (AudioContext 는 제스처 안에서 동기 unlock)
// - components/VideoStage   idle 한 클립 loop + 응답 조각 큐 (화면 전체, LOG D31)
// 화면(LOG D28 — 영상통화형): 영상이 화면 전체, 위에 이름·시간·상태·자막 켬/끔 → 마지막 대화 자막(CallCaptions),
// 아래에 글자 모드에서만 입력창 → 버튼 줄(CallControls). 지난 대화는 "대화 기록" 시트(HistorySheet)에서만.
// 자막을 위에 두는 이유: 세로 사진을 화면 높이에 맞추면 입이 화면 60~70% 높이에 와서, 아래 자막은 입을 가린다(FaceTime도 위).
// 이 파일은 화면 상태(status·loading·sending·messages·input)와 각 조각의 연결만 맡는다.

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { flushSync } from 'react-dom';
import { useNavigate, useParams } from 'react-router-dom';
import * as api from '@/lib/api';
import { getSpeechSupport } from '@/lib/speech';
import { clock, spokenDuration } from '@/lib/format';
import { useToast } from '@/components/Toast';
import VideoStage, { type VideoStageHandle } from '@/components/VideoStage';
import type { ChatMessage } from '@/components/ChatLog';
import CallStatusScreen from '@/components/CallStatusScreen';
import CallControls, { InsecureContextNotice } from '@/components/CallControls';
import CallCaptions from '@/components/CallCaptions';
import HistorySheet from '@/components/HistorySheet';
import TextInputBar from '@/components/TextInputBar';
import { useWebAudio } from '@/hooks/useWebAudio';
import { useJobRunner } from '@/hooks/useJobRunner';
import { useVoiceInput } from '@/hooks/useVoiceInput';
import { useSessionPrep } from '@/hooks/useSessionPrep';
import { useSessionSocket } from '@/hooks/useSessionSocket';

let chatMsgId = 1;

const STAGE_STATUS: Record<string, string> = {
  llm: '생각하고 있어요...',
  tts: '목소리를 만들고 있어요...',
  video: '얼굴 영상을 만들고 있어요...',
};
const END_CONFIRM_MS = 3000;
const RESUME_AFTER_ERROR_MS = 2500;
const CAPTIONS_KEY = 'socall.captions'; // 'off' 면 대화 자막을 숨긴다(LOG D28)
const VOICE_DOUBLE_TAP_MS = 800; // 마이크 버튼을 누른 뒤 이 안의 다음 탭은 무시 — 두 번 눌러 켜자마자 꺼지지 않게(LOG D29)

function loadCaptionsOn(): boolean {
  try {
    return localStorage.getItem(CAPTIONS_KEY) !== 'off';
  } catch {
    return true;
  }
}

export default function CallPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const [status, setStatus] = useState('연결 중...');
  const [loading, setLoading] = useState(false); // 응답 준비 오버레이(WAITING)
  const [sending, setSending] = useState(false); // 전송 버튼 비활성(작업·재생 중)
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [captionsOn, setCaptionsOn] = useState(loadCaptionsOn);
  const [historyOpen, setHistoryOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const lastMicTapAtRef = useRef(0);
  const bottomRef = useRef<HTMLDivElement>(null); // 아래 오버레이 — 토스트를 그 위에 띄운다

  const speechSupport = getSpeechSupport(); // 'ok' | 'insecure-context' | 'no-api' (B3)
  const speechSupported = speechSupport === 'ok';

  const stageRef = useRef<VideoStageHandle>(null);
  // 진행 중 턴의 말풍선 · 첫 조각을 받았는지(speaking)
  const turnRef = useRef<{ userId: number; replyId: number | null; speaking: boolean } | null>(null);
  const resumeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const endedSidRef = useRef<string | null>(null); // 이미 끊은 세션 — endCall 을 두 번 보내지 않게
  const audio = useWebAudio();
  const prep = useSessionPrep(sessionId);

  const appendMessage = useCallback((role: ChatMessage['role'], text: string) => {
    const id = chatMsgId++;
    setMessages((cur) => [...cur, { id, role, text }]);
    return id;
  }, []);

  // 진행 중 턴의 응답 말풍선을 text 로 맞춘다 — 없으면 만들고 있으면 고친다(서버가 처음 보낸 전체 글보다
  // 실제 전달된 글이 짧을 수 있다 — LOG D30).
  const setReplyText = useCallback(
    (text: string) => {
      const turn = turnRef.current;
      if (!turn || !text) return;
      if (turn.replyId === null) {
        turn.replyId = appendMessage('assistant', text);
        return;
      }
      const id = turn.replyId;
      setMessages((cur) =>
        cur.some((m) => m.id === id && m.text !== text) ? cur.map((m) => (m.id === id ? { ...m, text } : m)) : cur,
      );
    },
    [appendMessage],
  );

  const jobs = useJobRunner({
    sessionId,
    isWsOpen: () => socket.isOpen(),
    onStage: (stage, text) => {
      setStatus(STAGE_STATUS[stage] ?? '응답을 준비하고 있어요...');
      if (text) setReplyText(text); // 선표시
    },
    // 조각이 오는 대로 재생 큐에 넣는다(LOG D30). 첫 조각에서 대기 표시를 끈다.
    onSegment: ({ videoUrl, audioUrl, text }) => {
      const turn = turnRef.current;
      if (!turn?.speaking) {
        if (turn) turn.speaking = true;
        setLoading(false);
        setStatus('말하는 중...');
      }
      if (turn && turn.replyId === null && text) turn.replyId = appendMessage('assistant', text);
      // 음성을 먼저 디코드해 두고 영상이 흐르기 시작하면(playing) 바로 소리를 낸다(LOG D25 A/V 싱크).
      // 영상 로딩은 그동안 병렬로 진행된다(gate 는 재생 시작만 늦춘다). 앞 조각 소리는 끊지 않는다.
      let buffer: AudioBuffer | null = null;
      const gate = audio.loadAudio(audioUrl).then((b) => {
        buffer = b;
      });
      stageRef.current?.enqueueResponse(
        videoUrl,
        () => {
          if (buffer) audio.playBuffer(buffer);
        },
        gate,
      );
    },
    // 더 올 조각 없음 — 말풍선을 실제 전달된 글로 맞추고 큐를 봉한다. 큐가 다 끝나면 handleResponseEnded.
    onDone: ({ responseText }) => {
      setReplyText(responseText);
      turnRef.current = null;
      stageRef.current?.sealResponse();
    },
    onError: (errText, httpStatus) => {
      setLoading(false);
      setSending(false);
      const turn = turnRef.current;
      turnRef.current = null;
      if (httpStatus === 404) {
        prep.markMissing();
        return;
      }
      // 서버가 이 턴의 history 를 되돌렸다 → 먼저 보인 응답은 지우고 내 말풍선에 "다시 보내기".
      if (turn) {
        setMessages((cur) =>
          cur.filter((m) => m.id !== turn.replyId).map((m) => (m.id === turn.userId ? { ...m, failed: true } : m)),
        );
      }
      setStatus('오류: ' + (errText || '알 수 없는 오류'));
      pushToast(errText || '응답 생성 중 오류가 발생했습니다', 'error');
      // 음성 모드였다면 잠시 뒤 다시 듣는다(오류 문구를 읽을 시간 — 예전엔 마이크가 꺼진 채 멈췄다).
      if (resumeTimerRef.current) clearTimeout(resumeTimerRef.current);
      resumeTimerRef.current = setTimeout(() => {
        resumeTimerRef.current = null;
        voice.resume();
      }, RESUME_AFTER_ERROR_MS);
    },
  });

  const socket = useSessionSocket(
    sessionId,
    (msg) => {
      prep.handleMessage(msg);
      jobs.handleMessage(msg);
    },
    prep.markMissing, // WS 4404 — 서버가 세션을 모름(재시작·만료) → 통화 끝남 화면
  );

  // 전송 핵심 — 텍스트 폼·음성 최종 결과·다시 보내기 모두 이 경로.
  const submitText = useCallback(
    (raw: string, retryId?: number) => {
      const text = raw.trim();
      if (!text || jobs.isBusy()) return; // 빈 텍스트·작업/재생 중이면 무시(중복 작업 금지)
      // ★ 사용자 제스처 컨텍스트에서 동기 unlock (await 이전). 음성은 모드 진입 제스처에서 이미 unlock 됨.
      audio.ensureAudioContext();
      if (!jobs.submit(text)) return;
      let userId: number;
      if (retryId !== undefined) {
        userId = retryId;
        // 지금 다시 보낸 말이므로 맨 아래로 옮긴다 — 자막의 "마지막 대화"가 이 턴과 짝이 맞게(리뷰 D28)
        setMessages((cur) => {
          const m = cur.find((x) => x.id === retryId);
          return m ? [...cur.filter((x) => x.id !== retryId), { ...m, failed: false }] : cur;
        });
      } else {
        userId = appendMessage('user', text);
        setInput('');
      }
      turnRef.current = { userId, replyId: null, speaking: false };
      setLoading(true);
      setStatus('응답을 준비하고 있어요...');
      setSending(true);
    },
    [jobs, audio, appendMessage],
  );

  const voice = useVoiceInput({
    supported: speechSupported,
    isBusy: jobs.isBusy,
    onFinal: submitText,
    setStatus,
    pushToast,
  });

  const handleSend = useCallback(
    (e: FormEvent) => {
      e.preventDefault();
      submitText(input);
      // 휴대폰은 보내면 키보드를 내려 얼굴이 다시 보이게 한다(데스크톱은 이어서 쓰도록 포커스 유지).
      if (window.matchMedia?.('(pointer: coarse)').matches) inputRef.current?.blur();
    },
    [input, submitText],
  );

  const handleRetry = useCallback(
    (id: number) => {
      const msg = messages.find((m) => m.id === id);
      if (msg) submitText(msg.text, id);
    },
    [messages, submitText],
  );

  // 응답 영상 종료 → IDLE 복귀 (음성 모드면 다시 듣기 — 반-이중)
  const handleResponseEnded = useCallback(() => {
    stageRef.current?.endResponse();
    audio.stopAudio();
    setStatus('연결됨');
    setSending(false);
    jobs.finish();
    voice.resume();
  }, [audio, jobs, voice]);

  const handleResponseError = useCallback(() => {
    pushToast('응답 영상을 재생하지 못했어요. 다시 말씀해 주세요.', 'error');
    handleResponseEnded();
  }, [pushToast, handleResponseEnded]);

  // 음성 모드 진입 = 사용자 제스처 → AudioContext 동기 unlock 후 청취 시작
  const enableVoiceMode = useCallback(() => {
    audio.ensureAudioContext();
    voice.enableVoice();
  }, [audio, voice]);

  // 음성 버튼(LOG D29): 글자 모드면 음성 모드로(음소거는 풀린 채 바로 듣기), 음성 모드면 음소거 토글.
  // "대화 기록"을 열고 닫아도 음소거는 그대로다(마이크와 무관). 해제도 제스처라 AudioContext 를 같이 연다.
  const handleMicButton = useCallback(() => {
    const now = Date.now();
    if (now - lastMicTapAtRef.current < VOICE_DOUBLE_TAP_MS) return; // 두 번 눌림(진입·음소거·해제 모두)
    lastMicTapAtRef.current = now;
    // 직접 마이크를 다뤘으니 오류 뒤 자동 재청취 예약은 취소한다(늦게 울려 상태 문구를 "마이크 준비 중"으로 덮지 않게 — 리뷰 D29)
    if (resumeTimerRef.current) {
      clearTimeout(resumeTimerRef.current);
      resumeTimerRef.current = null;
    }
    if (voice.inputMode !== 'voice') {
      enableVoiceMode();
      return;
    }
    if (voice.muted) {
      audio.ensureAudioContext();
      voice.unmute();
    } else {
      voice.mute();
    }
  }, [voice, audio, enableVoiceMode]);

  // 글자 모드 = 입력창을 띄우고 바로 포커스. 입력창이 이 클릭 안에서 그려지도록 flushSync —
  // iOS 는 사용자 제스처 안에서 focus() 해야 키보드가 열린다. 이미 글자 모드면 포커스만(상태 문구를 덮지 않게).
  const enableTextMode = useCallback(() => {
    if (voice.inputMode !== 'text') flushSync(() => voice.enableText());
    inputRef.current?.focus();
  }, [voice]);

  const toggleCaptions = useCallback(() => {
    const next = !captionsOn;
    setCaptionsOn(next);
    try {
      localStorage.setItem(CAPTIONS_KEY, next ? 'on' : 'off');
    } catch {
      // 저장 불가(사생활 보호 모드 등)는 이번 통화에만 적용
    }
  }, [captionsOn]);

  const openHistory = useCallback(() => setHistoryOpen(true), []);
  const closeHistory = useCallback(() => setHistoryOpen(false), []);

  // 준비가 끝나면 idle 로드 + history (VideoStage 는 ready 일 때만 마운트된다)
  const ready = prep.phase === 'ready';
  useEffect(() => {
    if (!sessionId || !ready) return;
    const ac = new AbortController();
    setStatus('영상을 불러오고 있어요...');

    void (async () => {
      try {
        const data = await api.getIdle(sessionId);
        if (ac.signal.aborted) return;
        await stageRef.current?.loadIdle(data.idle_videos, ac.signal);
        if (ac.signal.aborted) return;
        setStatus('연결됨');
      } catch (err) {
        if (ac.signal.aborted) return;
        if (err instanceof api.ApiError && err.status === 404) {
          prep.markMissing();
          return;
        }
        setStatus('영상을 불러오지 못했습니다');
        pushToast('idle 영상을 불러오지 못했습니다', 'error');
      }
    })();

    void (async () => {
      try {
        const data = await api.getHistory(sessionId);
        if (ac.signal.aborted) return;
        for (const m of data.messages) {
          const text = (m.content ?? m.text ?? '') as string;
          if (text) appendMessage(m.role === 'assistant' ? 'assistant' : 'user', text);
        }
      } catch {
        // history 없음/실패는 치명적 아님
      }
    })();

    return () => ac.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, ready]);

  // 통화 시간 — 연결(ready)된 순간부터 센다. 끊을 때 "통화를 마쳤어요 · 3분 12초" 로 알린다(LOG D26).
  const connectedAtRef = useRef<number | null>(null);
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (!ready) return;
    connectedAtRef.current = Date.now();
    const id = setInterval(
      () => setElapsed(Math.floor((Date.now() - (connectedAtRef.current ?? Date.now())) / 1000)),
      1000,
    );
    return () => clearInterval(id);
  }, [ready]);

  // 토스트가 종료·대화 기록 버튼을 가리지 않게 아래 오버레이 높이만큼 띄운다(--toast-bottom, 리뷰 D28).
  useEffect(() => {
    const el = bottomRef.current;
    if (!ready || !el) return;
    const root = document.documentElement;
    const apply = () => root.style.setProperty('--toast-bottom', `${el.offsetHeight + 8}px`);
    apply();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(apply) : null;
    ro?.observe(el);
    return () => {
      ro?.disconnect();
      root.style.removeProperty('--toast-bottom');
    };
  }, [ready]);

  // 세션이 없으면 WS 재연결을 멈춘다.
  useEffect(() => {
    if (prep.phase === 'missing' || prep.phase === 'error') socket.close(); // keepalive 가 끝난 세션을 살려 두지 않게
  }, [prep.phase, socket]);

  // 통화 종료 2단계 확인 — 실수로 끊지 않도록 3초 안에 한 번 더 눌러야 한다.
  useEffect(() => {
    if (!confirmEnd) return;
    const id = setTimeout(() => setConfirmEnd(false), END_CONFIRM_MS);
    return () => clearTimeout(id);
  }, [confirmEnd]);

  useEffect(
    () => () => {
      if (resumeTimerRef.current) clearTimeout(resumeTimerRef.current);
    },
    [],
  );

  // 통화 끊기 → 서버의 응답 생성도 멈춘다(보내고 잊기 — 실패해도 나가는 건 막지 않는다, LOG D30 리뷰)
  const hangUp = useCallback((sid: string | undefined) => {
    if (!sid || endedSidRef.current === sid) return;
    endedSidRef.current = sid;
    api.endCall(sid);
  }, []);

  // 종료 버튼 없이 화면을 떠나도(뒤로 가기·다른 경로) 끊는다. StrictMode 개발 이중 마운트(정리→곧바로 다시 마운트)에선
  // 끊지 않게, 정리 뒤 같은 세션으로 다시 마운트되지 않았을 때만 보낸다.
  const mountedSidRef = useRef<string | null>(null);
  useEffect(() => {
    if (!sessionId) return;
    const sid = sessionId;
    mountedSidRef.current = sid;
    return () => {
      mountedSidRef.current = null;
      setTimeout(() => {
        if (mountedSidRef.current !== sid) hangUp(sid);
      }, 0);
    };
  }, [sessionId, hangUp]);

  const goHome = useCallback(() => {
    hangUp(sessionId);
    audio.stopAudio();
    voice.stop();
    jobs.close();
    socket.close();
    const startedAt = connectedAtRef.current;
    if (startedAt !== null)
      pushToast(`통화를 마쳤어요 · ${spokenDuration(Math.floor((Date.now() - startedAt) / 1000))}`, 'info');
    navigate('/');
  }, [sessionId, hangUp, audio, voice, jobs, socket, navigate, pushToast]);

  const handleEndCall = useCallback(() => {
    if (!confirmEnd) {
      setConfirmEnd(true);
      return;
    }
    goHome();
  }, [confirmEnd, goHome]);

  if (prep.phase !== 'ready') {
    return <CallStatusScreen phase={prep.phase} sessionId={sessionId ?? ''} info={prep.info} onHome={goHome} />;
  }

  const showInput = !speechSupported || voice.inputMode === 'text';

  return (
    <div className="h-dvh bg-black">
      <section className="relative h-full max-w-lg mx-auto w-full overflow-hidden text-white">
        {/* 영상 — 화면 전체 */}
        <VideoStage ref={stageRef} onResponseEnded={handleResponseEnded} onResponseError={handleResponseError} />

        {/* 위 — 누구와 · 통화 시간 · 상태 · 자막 켬/끔 → 마지막 대화 자막(이마·머리 쪽이라 눈·입을 가리지 않는다) */}
        <div className="absolute inset-x-0 top-0 z-10 flex flex-col gap-3">
          {/* 그라데이션은 머리말 내용과 함께 자란다(노치·큰 글씨 — 리뷰 D28) */}
          <div className="px-4 pt-[max(0.75rem,env(safe-area-inset-top))] pb-6 bg-gradient-to-b from-black/70 via-black/40 to-transparent">
            <div className="flex items-center justify-between gap-3">
              <span className="text-xl font-semibold truncate [text-shadow:0_1px_3px_rgb(0_0_0/0.8)]">
                {prep.info?.contact_name || '영상통화'}
              </span>
              <span
                role="timer"
                className="text-lg tabular-nums text-white/90 [text-shadow:0_1px_3px_rgb(0_0_0/0.8)]"
                aria-label={`통화 시간 ${spokenDuration(elapsed)}`}
              >
                {clock(elapsed)}
              </span>
            </div>
            <div className="mt-1.5 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 min-w-0 text-base text-white/90" aria-live="polite">
                <span
                  className={`w-2.5 h-2.5 rounded-full flex-shrink-0 ${loading ? 'bg-amber-400 animate-pulse' : 'bg-emerald-400'}`}
                />
                <span className="truncate [text-shadow:0_1px_3px_rgb(0_0_0/0.8)]">{status}</span>
              </div>
              <button
                type="button"
                onClick={toggleCaptions}
                className="flex-shrink-0 min-h-11 px-4 rounded-full text-base font-medium bg-black/40 backdrop-blur-sm hover:bg-black/55 [text-shadow:0_1px_2px_rgb(0_0_0/0.6)]"
              >
                {captionsOn ? '자막 끄기' : '자막 켜기'}
              </button>
            </div>
          </div>
          <CallCaptions
            messages={messages}
            showConversation={captionsOn}
            interimText={voice.inputMode === 'voice' ? voice.interimText : ''}
            hint={voice.inputMode === 'voice' ? voice.voiceHint : null}
            listening={voice.inputMode === 'voice' && voice.listening}
            muted={voice.inputMode === 'voice' && voice.muted}
            waiting={loading}
            onRetry={handleRetry}
            retryDisabled={sending}
            onOpenHistory={openHistory}
          />
        </div>

        {/* 아래 — 종료 확인 · (글자 모드) 입력창 · 버튼 줄 */}
        <div
          ref={bottomRef}
          className="absolute inset-x-0 bottom-0 z-10 flex flex-col gap-3 pt-10 pb-[max(1rem,env(safe-area-inset-bottom))] bg-gradient-to-t from-black/60 via-black/25 to-transparent"
        >
          {/* 늘 붙어 있는 알림 영역 — 문구가 바뀔 때 화면 낭독기가 읽는다(리뷰 D28) */}
          <p
            role="status"
            className={
              confirmEnd ? 'mx-4 rounded-full bg-red-600 px-4 py-2 text-center text-base font-semibold' : 'sr-only'
            }
          >
            {confirmEnd ? '한 번 더 누르면 통화가 끝나요' : ''}
          </p>
          {speechSupport === 'insecure-context' && <InsecureContextNotice />}
          {showInput && (
            <TextInputBar ref={inputRef} value={input} onChange={setInput} onSubmit={handleSend} disabled={sending} />
          )}
          <CallControls
            speechSupported={speechSupported}
            mode={voice.inputMode}
            listening={voice.listening}
            muted={voice.muted}
            confirmEnd={confirmEnd}
            historyOpen={historyOpen}
            onVoice={handleMicButton}
            onText={enableTextMode}
            onHistory={openHistory}
            onEnd={handleEndCall}
          />
        </div>

        {historyOpen && (
          <HistorySheet messages={messages} onRetry={handleRetry} retryDisabled={sending} onClose={closeHistory} />
        )}
      </section>
    </div>
  );
}

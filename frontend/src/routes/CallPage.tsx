// 통화 화면 — call.js / call.html 상태머신을 React 로 이식 (PLAN Phase 3, TRD §5.3/§5.4, WIREFRAMES §3).
//
// 상태머신: LOADING → IDLE ⇄ WAITING → PLAYING → IDLE
// - 비디오 3개(idle-a/idle-b/response)는 useRef 로 관리(렌더 비유발), 더블 버퍼 스왑은 명령형 ref 로직.
// - 영상은 항상 muted+playsInline(모바일 자동재생 보장). 오디오는 Web Audio 로 별도 재생.
// - AudioContext 는 전송 제스처(onSubmit) 안에서 동기 unlock (useEffect mount 금지 — iOS 차단).
// - WS job_complete 우선, 미연결 시 1.5s 폴링 폴백. 단일 useEffect cleanup 으로 ws/interval/blob/audio 정리.
// - WS 연결은 lib/ws.ts 가 idempotent 하게 처리 → StrictMode 이중 마운트에도 중복 소켓 없음.

import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import * as api from '@/lib/api';
import { connect as wsConnect, type WsHandle, type JobCompleteMessage } from '@/lib/ws';
import { useToast } from '@/components/Toast';

interface ChatMessage {
  id: number;
  role: 'user' | 'assistant';
  text: string;
}

const POLL_MS = 1500;
let chatMsgId = 1;

export default function CallPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  // ── 렌더에 반영되는 상태 ──
  const [status, setStatus] = useState('연결 중...');
  const [provider, setProvider] = useState<string | null>(null); // FR-22: 마지막 응답 제공자
  const [loading, setLoading] = useState(false); // 로딩 오버레이(WAITING)
  const [sending, setSending] = useState(false); // 전송 버튼 비활성(작업 진행 중)
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');

  // ── 명령형 ref (렌더 비유발) ──
  const idleARef = useRef<HTMLVideoElement>(null);
  const idleBRef = useRef<HTMLVideoElement>(null);
  const responseRef = useRef<HTMLVideoElement>(null);
  const chatAreaRef = useRef<HTMLDivElement>(null);

  const idleBlobsRef = useRef<string[]>([]); // objectURL 배열
  const idleIndexRef = useRef(0);
  const activeBufRef = useRef<HTMLVideoElement | null>(null);
  const standbyBufRef = useRef<HTMLVideoElement | null>(null);
  // standby 가 예약한 다음 인덱스 (DOM 의 _idleIndex 대용)
  const standbyIndexRef = useRef(0);

  const currentJobIdRef = useRef<string | null>(null);
  const wsHandleRef = useRef<WsHandle | null>(null);
  const pollIdRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const audioCtxRef = useRef<AudioContext | null>(null);
  const audioSourceRef = useRef<AudioBufferSourceNode | null>(null);

  // ──────────────────────────────────────────────
  // 채팅
  // ──────────────────────────────────────────────
  const appendMessage = useCallback((role: 'user' | 'assistant', text: string) => {
    setMessages((cur) => [...cur, { id: chatMsgId++, role, text }]);
  }, []);

  useEffect(() => {
    // 새 메시지마다 하단으로 스크롤
    const el = chatAreaRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  // ──────────────────────────────────────────────
  // Idle 영상 더블 버퍼 (call.js pickNextIndex/preloadStandby/playNextIdle/swapToStandby 이식)
  // ──────────────────────────────────────────────
  const pickNextIndex = useCallback(() => {
    const blobs = idleBlobsRef.current;
    if (blobs.length <= 1) return 0;
    let next: number;
    do {
      next = Math.floor(Math.random() * blobs.length);
    } while (next === idleIndexRef.current);
    return next;
  }, []);

  const preloadStandby = useCallback(() => {
    const standby = standbyBufRef.current;
    const blobs = idleBlobsRef.current;
    if (!standby || blobs.length === 0) return;
    const nextIdx = pickNextIndex();
    standby.src = blobs[nextIdx];
    standby.load();
    standbyIndexRef.current = nextIdx;
  }, [pickNextIndex]);

  const playNextIdle = useCallback(() => {
    const active = activeBufRef.current;
    const blobs = idleBlobsRef.current;
    if (!active || blobs.length === 0) return;
    active.src = blobs[idleIndexRef.current];
    active.style.display = 'block';
    void active.play().catch(() => {});
    preloadStandby();
  }, [preloadStandby]);

  const swapToStandby = useCallback(() => {
    const active = activeBufRef.current;
    const standby = standbyBufRef.current;
    if (!active || !standby) return;

    idleIndexRef.current = standbyIndexRef.current;
    standby.style.display = 'block';
    void standby.play().catch(() => {});
    active.style.display = 'none';

    // 버퍼 스왑
    activeBufRef.current = standby;
    standbyBufRef.current = active;

    preloadStandby();
  }, [preloadStandby]);

  // ──────────────────────────────────────────────
  // Web Audio (call.js ensureAudioContext/playAudioFromUrl/stopAudio 이식)
  // ──────────────────────────────────────────────
  const ensureAudioContext = useCallback(() => {
    // 반드시 사용자 제스처 안에서 동기 호출 (await 이전).
    if (!audioCtxRef.current) {
      const Ctor =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (Ctor) audioCtxRef.current = new Ctor();
    }
    const ctx = audioCtxRef.current;
    if (ctx && ctx.state === 'suspended') {
      void ctx.resume();
    }
  }, []);

  const stopAudio = useCallback(() => {
    if (audioSourceRef.current) {
      try {
        audioSourceRef.current.stop();
      } catch {
        // noop
      }
      audioSourceRef.current = null;
    }
  }, []);

  const playAudioFromUrl = useCallback(
    async (url: string) => {
      const ctx = audioCtxRef.current;
      if (!ctx) return;
      stopAudio();
      try {
        const resp = await fetch(url);
        const arrayBuffer = await resp.arrayBuffer();
        const audioBuffer = await ctx.decodeAudioData(arrayBuffer);
        const source = ctx.createBufferSource();
        source.buffer = audioBuffer;
        source.connect(ctx.destination);
        source.start(0);
        audioSourceRef.current = source;
      } catch (e) {
        console.error('Audio playback failed:', e);
      }
    },
    [stopAudio],
  );

  // ──────────────────────────────────────────────
  // 응답 영상 재생 (call.js playResponse 이식)
  // ──────────────────────────────────────────────
  const playResponse = useCallback(
    (videoUrl: string, audioUrl: string, responseText: string, llmProvider?: string) => {
      const responseVideo = responseRef.current;
      setLoading(false);
      setStatus('말하는 중...');
      if (llmProvider) setProvider(llmProvider); // FR-22

      appendMessage('assistant', responseText);

      // idle 숨기기
      if (activeBufRef.current) activeBufRef.current.style.display = 'none';
      if (standbyBufRef.current) standbyBufRef.current.style.display = 'none';

      if (!responseVideo) return;

      // 영상은 항상 muted (autoplay 보장)
      responseVideo.muted = true;
      responseVideo.style.display = 'block';
      responseVideo.src = videoUrl;

      const onReady = () => {
        void responseVideo.play().catch((e) => {
          console.error('[SoCall] video play failed:', e);
        });
        void playAudioFromUrl(audioUrl);
      };

      responseVideo.addEventListener('canplay', onReady, { once: true });

      // 이미 로드 완료(캐시) 대비
      if (responseVideo.readyState >= 3) {
        responseVideo.removeEventListener('canplay', onReady);
        onReady();
      }
    },
    [appendMessage, playAudioFromUrl],
  );

  // ──────────────────────────────────────────────
  // 작업 완료/에러 처리 (WS·폴링 공통)
  // ──────────────────────────────────────────────
  const stopPolling = useCallback(() => {
    if (pollIdRef.current !== null) {
      clearTimeout(pollIdRef.current);
      pollIdRef.current = null;
    }
  }, []);

  const handleJobError = useCallback(
    (errText?: string) => {
      setStatus('오류: ' + (errText || '알 수 없는 오류'));
      setLoading(false);
      setSending(false);
      currentJobIdRef.current = null;
      stopPolling();
      pushToast(errText || '응답 생성 중 오류가 발생했습니다', 'error');
    },
    [pushToast, stopPolling],
  );

  // 폴링 폴백 (call.js pollJobStatus 이식). setTimeout 체인으로 cleanup 가능하게 구성.
  const pollJobStatus = useCallback(
    (jobId: string) => {
      const tick = async () => {
        if (currentJobIdRef.current !== jobId) return; // 작업이 끝났거나 교체됨
        try {
          const data = await api.getStatus(sessionId ?? '', jobId);
          if (currentJobIdRef.current !== jobId) return;
          if (data.status === 'done') {
            stopPolling();
            playResponse(
              data.video_url ?? '',
              data.audio_url ?? '',
              data.response_text ?? '',
              data.llm_provider,
            );
            return;
          }
          if (data.status === 'error') {
            handleJobError(data.error);
            return;
          }
        } catch {
          // 네트워크 오류 → 계속 재시도
        }
        pollIdRef.current = setTimeout(() => void tick(), POLL_MS);
      };
      pollIdRef.current = setTimeout(() => void tick(), POLL_MS);
    },
    [sessionId, playResponse, handleJobError, stopPolling],
  );

  const onWsMessage = useCallback(
    (msg: JobCompleteMessage) => {
      if (msg.type !== 'job_complete' || msg.job_id !== currentJobIdRef.current) return;
      stopPolling(); // WS 가 응답했으니 폴백 중단
      if (msg.status === 'done') {
        playResponse(
          msg.video_url ?? '',
          msg.audio_url ?? '',
          msg.response_text ?? '',
          msg.llm_provider,
        );
      } else {
        handleJobError(msg.error);
      }
    },
    [playResponse, handleJobError, stopPolling],
  );
  // onWsMessage 를 ref 로 들고 있어 useEffect 의존성 없이 최신 핸들러 사용 (WS 재연결 방지).
  const onWsMessageRef = useRef(onWsMessage);
  useEffect(() => {
    onWsMessageRef.current = onWsMessage;
  }, [onWsMessage]);

  // ──────────────────────────────────────────────
  // 전송 (call.js sendMessage 이식)
  // ──────────────────────────────────────────────
  const handleSend = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      const text = input.trim();
      if (!text || currentJobIdRef.current) return;

      // ★ 사용자 제스처 컨텍스트에서 동기 unlock (await 이전)
      ensureAudioContext();

      appendMessage('user', text);
      setInput('');
      setLoading(true);
      setStatus('응답을 준비하고 있어요...');
      setSending(true);

      void (async () => {
        try {
          const data = await api.sendMessage(sessionId ?? '', text);
          currentJobIdRef.current = data.job_id;

          // WS 소켓이 실제로 OPEN 상태가 아니면 폴링 폴백 시작
          // (call.js 의 `ws.readyState !== WebSocket.OPEN` 시맨틱 복원).
          // CONNECTING/CLOSED/재연결 중에는 핸들이 truthy 라도 폴백이 발화해야 한다.
          if (!wsHandleRef.current || !wsHandleRef.current.isOpen()) {
            pollJobStatus(data.job_id);
          }
        } catch (err) {
          handleJobError(err instanceof Error ? err.message : undefined);
        }
      })();
    },
    [input, sessionId, ensureAudioContext, appendMessage, pollJobStatus, handleJobError],
  );

  // ──────────────────────────────────────────────
  // 응답 영상 종료 → IDLE 복귀
  // ──────────────────────────────────────────────
  const handleResponseEnded = useCallback(() => {
    const responseVideo = responseRef.current;
    if (responseVideo) responseVideo.style.display = 'none';
    stopAudio();
    swapToStandby();
    setStatus('연결됨');
    setSending(false);
    currentJobIdRef.current = null;
  }, [stopAudio, swapToStandby]);

  // ──────────────────────────────────────────────
  // 라이프사이클: 단일 useEffect (idle 로드 + WS 연결 + history)
  // ──────────────────────────────────────────────
  useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;

    // 버퍼 초기화
    activeBufRef.current = idleARef.current;
    standbyBufRef.current = idleBRef.current;

    // idle ended → 응답 미재생 중일 때만 swap
    const idleEndedHandler = () => {
      const responseVideo = responseRef.current;
      if (!responseVideo || responseVideo.style.display === 'none') {
        swapToStandby();
      }
    };
    const idleA = idleARef.current;
    const idleB = idleBRef.current;
    idleA?.addEventListener('ended', idleEndedHandler);
    idleB?.addEventListener('ended', idleEndedHandler);

    // 응답 영상 ended
    const responseVideo = responseRef.current;
    responseVideo?.addEventListener('ended', handleResponseEnded);

    // WS 연결 (idempotent 핸들). ref 핸들러를 통해 최신 콜백 사용.
    wsHandleRef.current = wsConnect(sessionId, (msg) => onWsMessageRef.current(msg));

    // idle 영상 blob 로드 → 재생, history 로드
    void (async () => {
      try {
        const data = await api.getIdle(sessionId);
        if (cancelled) return;
        for (const url of data.idle_videos) {
          const blob = await fetch(url).then((r) => r.blob());
          if (cancelled) return;
          idleBlobsRef.current.push(URL.createObjectURL(blob));
        }
        if (cancelled) return;
        playNextIdle();
        setStatus('연결됨');
      } catch {
        if (!cancelled) {
          setStatus('영상을 불러오지 못했습니다');
          pushToast('idle 영상을 불러오지 못했습니다', 'error');
        }
      }
    })();

    void (async () => {
      try {
        const data = await api.getHistory(sessionId);
        if (cancelled) return;
        for (const m of data.messages) {
          const role = m.role === 'assistant' ? 'assistant' : 'user';
          const text = (m.content ?? m.text ?? '') as string;
          if (text) appendMessage(role, text);
        }
      } catch {
        // history 없음/실패는 치명적 아님
      }
    })();

    // ── cleanup: ws/interval/blob/audio 모두 정리 ──
    return () => {
      cancelled = true;
      idleA?.removeEventListener('ended', idleEndedHandler);
      idleB?.removeEventListener('ended', idleEndedHandler);
      responseVideo?.removeEventListener('ended', handleResponseEnded);

      stopPolling();
      stopAudio();

      if (wsHandleRef.current) {
        wsHandleRef.current.close();
        wsHandleRef.current = null;
      }

      // blob objectURL revoke
      for (const url of idleBlobsRef.current) {
        URL.revokeObjectURL(url);
      }
      idleBlobsRef.current = [];

      // AudioContext 정리
      if (audioCtxRef.current) {
        void audioCtxRef.current.close().catch(() => {});
        audioCtxRef.current = null;
      }
      currentJobIdRef.current = null;
    };
    // sessionId 만 의존 — 콜백들은 ref/안정 참조라 재마운트 유발 안 함.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  // ──────────────────────────────────────────────
  // 통화 종료
  // ──────────────────────────────────────────────
  const handleEndCall = useCallback(() => {
    stopAudio();
    if (wsHandleRef.current) {
      wsHandleRef.current.close();
      wsHandleRef.current = null;
    }
    navigate('/');
  }, [navigate, stopAudio]);

  // ──────────────────────────────────────────────
  // 렌더 (call.html 레이아웃을 Tailwind 로 이식)
  // ──────────────────────────────────────────────
  return (
    <section className="flex flex-col h-[calc(100dvh-3.5rem)] max-w-lg mx-auto w-full">
      {/* 영상 영역 (full-bleed) */}
      <div className="relative flex-1 min-h-0 bg-slate-900 overflow-hidden">
        <video
          ref={idleARef}
          muted
          playsInline
          autoPlay
          className="absolute inset-0 w-full h-full object-cover"
        />
        <video
          ref={idleBRef}
          muted
          playsInline
          className="absolute inset-0 w-full h-full object-cover"
          style={{ display: 'none' }}
        />
        <video
          ref={responseRef}
          muted
          playsInline
          className="absolute inset-0 w-full h-full object-cover"
          style={{ display: 'none' }}
        />

        {/* 로딩 오버레이 (3-dot) */}
        {loading && (
          <div className="absolute inset-0 flex items-center justify-center bg-slate-900/40 backdrop-blur-sm">
            <div className="flex gap-2">
              <span className="w-3 h-3 rounded-full bg-white/90 animate-bounce [animation-delay:-0.3s]" />
              <span className="w-3 h-3 rounded-full bg-white/90 animate-bounce [animation-delay:-0.15s]" />
              <span className="w-3 h-3 rounded-full bg-white/90 animate-bounce" />
            </div>
          </div>
        )}
      </div>

      {/* 상태 바 + LLM 모드 (FR-22) */}
      <div className="flex items-center gap-2 px-4 py-2 bg-white border-t border-slate-200 text-sm text-slate-600">
        <span className="w-2 h-2 rounded-full bg-emerald-400 flex-shrink-0" />
        <span className="truncate">{status}</span>
        {provider && (
          <span
            className={`ml-auto flex-shrink-0 text-xs px-2 py-0.5 rounded-full ${
              provider === 'ollama'
                ? 'bg-amber-100 text-amber-700'
                : 'bg-indigo-100 text-indigo-700'
            }`}
            title={`LLM 제공자: ${provider}`}
          >
            {provider === 'ollama' ? '로컬 모드로 응답' : `${provider}`}
          </span>
        )}
      </div>

      {/* 대화 기록 */}
      <div
        ref={chatAreaRef}
        className="flex flex-col gap-2 px-4 py-3 bg-slate-50 overflow-y-auto scrollbar-thin"
        style={{ maxHeight: '30vh' }}
      >
        {messages.map((m) => (
          <div
            key={m.id}
            className={`max-w-[80%] px-3.5 py-2 rounded-2xl text-sm leading-relaxed break-words ${
              m.role === 'user'
                ? 'self-end bg-indigo-600 text-white rounded-br-md'
                : 'self-start bg-white text-slate-800 border border-slate-200 rounded-bl-md'
            }`}
          >
            {m.text}
          </div>
        ))}
      </div>

      {/* 입력 영역 */}
      <form
        onSubmit={handleSend}
        className="flex items-center gap-2 px-4 py-3 bg-white border-t border-slate-200"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="말씀을 입력하세요..."
          autoComplete="off"
          enterKeyHint="send"
          className="flex-1 min-w-0 px-4 py-2.5 rounded-full bg-slate-100 border border-slate-200 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-300"
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          aria-label="전송"
          className="flex-shrink-0 w-11 h-11 rounded-full bg-socall-gradient text-white flex items-center justify-center shadow-glow-sm disabled:opacity-40 disabled:cursor-not-allowed transition-opacity"
        >
          ▶
        </button>
      </form>

      {/* 통화 종료 */}
      <div className="px-4 pb-4 bg-white">
        <button
          type="button"
          onClick={handleEndCall}
          aria-label="통화 종료"
          className="w-full py-3 rounded-full bg-red-500 text-white font-semibold text-sm hover:bg-red-600 transition-colors"
        >
          통화 종료
        </button>
      </div>
    </section>
  );
}

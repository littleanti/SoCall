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
import { createRecognizer, getSpeechSupport, type SpeechHandle } from '@/lib/speech';
import { useToast } from '@/components/Toast';

// 입력 모드 — 텍스트(기존)와 음성(Phase 6, 핸즈프리).
type InputMode = 'text' | 'voice';

// 침묵으로 인식이 끝났을 때 재청취까지의 최소 간격 (타이트 무한루프 방지).
const RELISTEN_MS = 400;
// 연속 무발화(침묵) 재청취 한도 — 초과 시 텍스트 모드로 폴백. 어르신이 자리를 비운 경우
// 마이크가 무한정 켜져 있지 않도록 하는 상한(대략 MAX_SILENT_CYCLES × (인식세션+0.4s)).
const MAX_SILENT_CYCLES = 8;
// 무발화가 이 횟수에 이르면 폴백 전에 마이크 점검 힌트를 먼저 노출 (VOICE_TROUBLESHOOTING B4 —
// OS 가 무음 스트림을 주는 경우 "사용자 침묵"과 구분이 안 되므로 점검을 유도).
const SILENT_HINT_CYCLES = 3;
// start() 후 onstart 미도착 감지 워치독 — Chrome 의 abort 직후 무성 시작 실패 경합 대응 (B1).
const START_WATCHDOG_MS = 1000;
// 무성 시작 실패 연속 재시도 상한 — 초과 시 텍스트 모드 폴백.
const MAX_START_RETRIES = 3;

// 회복 불가능한 인식 오류 → 즉시 루프 중단 + 원인별 안내 (B2). 코드별 메시지는
// VOICE_TROUBLESHOOTING §2 의 원인 분석과 1:1 대응한다.
const FATAL_SPEECH_ERRORS: Record<string, string> = {
  'not-allowed': '마이크 사용이 허용되지 않았어요. 주소창 자물쇠에서 마이크를 허용해 주세요. 텍스트로 대화해요.',
  'service-not-allowed': '브라우저가 음성 인식 서비스를 허용하지 않아요. 텍스트로 대화해요.',
  network: '음성 인식 서버에 연결할 수 없어요 — 브라우저 음성 인식은 인터넷 연결이 필요해요. 텍스트로 대화해요.',
  'audio-capture': '마이크를 찾을 수 없어요. 마이크 연결과 입력 장치 설정을 확인해 주세요.',
  'language-not-supported': '이 브라우저는 한국어 음성 인식을 지원하지 않아요. 텍스트로 대화해요.',
};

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

  // ── 음성통화 모드 상태 (Phase 6) ──
  const speechSupport = getSpeechSupport(); // 'ok' | 'insecure-context' | 'no-api' (B3)
  const speechSupported = speechSupport === 'ok';
  const [inputMode, setInputMode] = useState<InputMode>('text');
  const [listening, setListening] = useState(false); // 마이크 청취 중(LISTENING) — 펄스 표시용
  const [interimText, setInterimText] = useState(''); // 라이브 자막(중간 인식 결과)
  const [voiceHint, setVoiceHint] = useState<string | null>(null); // 마이크 점검/재발화 안내 (B4/B5)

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

  // ── 음성통화 ref (렌더 비유발 · 비동기/이벤트 콜백에서 stale closure 회피) ──
  const recognizerRef = useRef<SpeechHandle | null>(null);
  const inputModeRef = useRef<InputMode>('text'); // 콜백에서 읽는 현재 모드(상태 미러)
  const relistenTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sawFinalRef = useRef(false); // 직전 인식 세션에서 최종 결과를 받았는지 (침묵 종료 판별)
  const silentCyclesRef = useRef(0); // 연속 무발화 재청취 횟수 (상한 도달 시 텍스트 폴백)
  const watchdogRef = useRef<ReturnType<typeof setTimeout> | null>(null); // onstart 미도착 워치독 (B1)
  const startRetriesRef = useRef(0); // 무성 시작 실패 연속 재시도 횟수
  // startListening 자기 자신을 타이머에서 재호출하기 위한 ref (useCallback 자기참조 의존성 회피).
  const startListeningRef = useRef<() => void>(() => {});

  // inputMode 상태를 ref 로 미러 — 이벤트/타이머 콜백이 항상 최신 모드를 읽도록.
  useEffect(() => {
    inputModeRef.current = inputMode;
  }, [inputMode]);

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
  // 재청취 타이머 정리 (음성 모드)
  // ──────────────────────────────────────────────
  const clearRelisten = useCallback(() => {
    if (relistenTimerRef.current !== null) {
      clearTimeout(relistenTimerRef.current);
      relistenTimerRef.current = null;
    }
  }, []);

  const clearWatchdog = useCallback(() => {
    if (watchdogRef.current !== null) {
      clearTimeout(watchdogRef.current);
      watchdogRef.current = null;
    }
  }, []);

  // ──────────────────────────────────────────────
  // 전송 핵심 로직 (call.js sendMessage 이식). 폼 onSubmit·음성 최종결과 모두 이 함수를 거친다.
  // ──────────────────────────────────────────────
  const submitText = useCallback(
    (raw: string) => {
      const text = raw.trim();
      if (!text || currentJobIdRef.current) return; // 빈 텍스트·작업 진행 중이면 무시(중복 작업 금지)

      // ★ 사용자 제스처 컨텍스트에서 동기 unlock (await 이전) — 텍스트는 onSubmit, 음성은 모드 진입 제스처에서 unlock 됨.
      ensureAudioContext();

      appendMessage('user', text);
      setInput('');
      setInterimText('');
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
    [sessionId, ensureAudioContext, appendMessage, pollJobStatus, handleJobError],
  );

  // 텍스트 폼 제출 → submitText 로 위임.
  const handleSend = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      submitText(input);
    },
    [input, submitText],
  );

  // ──────────────────────────────────────────────
  // 음성 모드 중단 + 텍스트 모드 전환 공통 경로 (회복 불가 오류·무발화 상한·시작 실패 상한)
  // ──────────────────────────────────────────────
  const fallbackToText = useCallback(
    (message: string, kind: 'error' | 'info' = 'error') => {
      sawFinalRef.current = true; // onend 의 재청취 차단
      clearRelisten();
      clearWatchdog();
      startRetriesRef.current = 0;
      silentCyclesRef.current = 0;
      recognizerRef.current?.abort();
      setListening(false);
      setInterimText('');
      setVoiceHint(null);
      setInputMode('text');
      inputModeRef.current = 'text'; // 즉시 미러 (콜백이 최신 모드를 읽도록)
      setStatus('연결됨');
      pushToast(message, kind);
    },
    [clearRelisten, clearWatchdog, pushToast],
  );

  // ──────────────────────────────────────────────
  // 음성 청취 시작 (반-이중: 작업 진행 중·음성모드 아님이면 금지)
  // ──────────────────────────────────────────────
  const startListening = useCallback(() => {
    if (inputModeRef.current !== 'voice') return;
    if (currentJobIdRef.current) return; // 작업 진행 중에는 마이크 OFF (에코 방지 — FR-28)
    if (!recognizerRef.current) return;
    clearRelisten();
    clearWatchdog();
    sawFinalRef.current = false;
    setInterimText('');
    setStatus('마이크 준비 중...');
    recognizerRef.current.start(); // idempotent — listening UI 는 onstart(onSpeechStart)에서 켠다
    // onstart 워치독 (B1): Chrome 은 abort() 직후의 start() 가 예외도 이벤트도 없이 실패할 수
    // 있다(winding-down 경합). 낙관적 플래그로 가리지 않고 실제 onstart 미도착을 감지해 재시도한다.
    watchdogRef.current = setTimeout(() => {
      watchdogRef.current = null;
      if (recognizerRef.current?.isListening()) return; // 정상 시작됨 (onstart 가 먼저 도착)
      if (inputModeRef.current !== 'voice' || currentJobIdRef.current) return;
      startRetriesRef.current += 1;
      if (startRetriesRef.current >= MAX_START_RETRIES) {
        fallbackToText('음성 인식을 시작하지 못했어요. 텍스트로 대화해요. (새로고침 후 다시 시도해 보세요)');
        return;
      }
      recognizerRef.current?.abort(); // 엔진 상태 리셋 후 재시도
      startListeningRef.current();
    }, START_WATCHDOG_MS);
  }, [clearRelisten, clearWatchdog, fallbackToText]);
  // startListening 의 최신본을 ref 로 유지 (위 재시도 타이머가 자기참조 의존성 없이 호출).
  useEffect(() => {
    startListeningRef.current = startListening;
  }, [startListening]);

  // 음성 청취 중단 (재청취·워치독 타이머도 함께 정리).
  const stopListening = useCallback(() => {
    clearRelisten();
    clearWatchdog();
    recognizerRef.current?.abort();
    setListening(false);
    setInterimText('');
  }, [clearRelisten, clearWatchdog]);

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

    // 음성 모드면 응답 재생이 끝난 지금(반-이중: 재생 중에는 마이크 OFF) 다시 청취 시작.
    if (inputModeRef.current === 'voice') {
      startListening();
    }
  }, [stopAudio, swapToStandby, startListening]);
  // handleResponseEnded 는 마운트 시 1회 addEventListener 되므로 ref 로 최신 핸들러를 유지 (onWsMessageRef 패턴).
  const handleResponseEndedRef = useRef(handleResponseEnded);
  useEffect(() => {
    handleResponseEndedRef.current = handleResponseEnded;
  }, [handleResponseEnded]);

  // ──────────────────────────────────────────────
  // 음성 인식 콜백 (recognizer 는 마운트 시 1회 생성 → ref 로 최신 콜백 위임, stale closure 회피)
  // ──────────────────────────────────────────────
  // 인식이 실제 시작(onstart)됐을 때 — listening UI 는 여기서만 켠다 (B1: 낙관적 마킹 금지).
  const onSpeechStart = useCallback(() => {
    clearWatchdog();
    startRetriesRef.current = 0;
    if (inputModeRef.current !== 'voice') {
      recognizerRef.current?.abort(); // 시작 직전 모드가 바뀐 경합 — 즉시 중단
      return;
    }
    setListening(true);
    setStatus('듣고 있어요...');
  }, [clearWatchdog]);

  const onSpeechResult = useCallback(
    (text: string, isFinal: boolean) => {
      if (inputModeRef.current !== 'voice') return;
      setVoiceHint(null); // 결과가 온다 = 마이크·인식 체인 정상 → 점검 힌트 해제
      if (isFinal) {
        if (currentJobIdRef.current) return; // 이미 작업 진행 중 → 중복 전송 방지
        // 턴 종료: 인식 즉시 중단 후 텍스트와 동일 경로로 전송.
        // stop() 대신 abort() — 버퍼 flush 로 2차 isFinal 이 들어와 중복 POST 되는 창을 닫는다(이미 text 확보).
        sawFinalRef.current = true;
        silentCyclesRef.current = 0; // 발화 성공 → 침묵 카운터 리셋
        recognizerRef.current?.abort();
        setListening(false);
        setInterimText('');
        submitText(text);
      } else {
        // 중간 결과 → 라이브 자막만 갱신.
        setInterimText(text);
      }
    },
    [submitText],
  );

  const onSpeechError = useCallback(
    (err: string) => {
      clearRelisten();
      clearWatchdog();
      setListening(false);
      setInterimText('');
      const fatal = FATAL_SPEECH_ERRORS[err];
      if (fatal) {
        // 회복 불가(권한 거부·network·장치 없음 등) → 재청취 루프 즉시 중단 + 원인별 안내 (B2).
        fallbackToText(fatal);
        return;
      }
      if (err === 'no-speech' || err === 'aborted') {
        // 침묵·중단(일시적) → onend 에서 재청취 로직이 처리하므로 조용히 무시.
        return;
      }
      // 미지의 오류 → 안내만, 재청취는 onend 가 판단.
      pushToast('음성 인식에 문제가 있어요: ' + err, 'error');
    },
    [clearRelisten, clearWatchdog, fallbackToText, pushToast],
  );

  const onSpeechEnd = useCallback(() => {
    setListening(false);
    // 최종 결과 없이 침묵으로 종료됐고, 여전히 음성모드·작업 없음이면 재청취 (대기 유지).
    // 타이트 무한루프 방지를 위해 짧은 지연 후 재시작.
    if (sawFinalRef.current) return;
    if (inputModeRef.current !== 'voice') return;
    if (currentJobIdRef.current) return;
    silentCyclesRef.current += 1;
    // 무음이 이어지면 "사용자 침묵"이 아니라 마이크가 소리를 못 받는 경우(OS 권한·장치 오설정)일 수
    // 있다 → 폴백 전에 점검 힌트를 먼저 노출 (B4).
    if (silentCyclesRef.current >= SILENT_HINT_CYCLES) {
      setVoiceHint('소리가 들리지 않아요 — 마이크 연결과 시스템 마이크 권한을 확인해 주세요');
    }
    // 연속 무발화 상한 도달 → 텍스트 모드로 폴백 (어르신이 자리를 비워 마이크가 무한정 켜지는 것 방지).
    if (silentCyclesRef.current >= MAX_SILENT_CYCLES) {
      fallbackToText('한동안 말씀이 없어 텍스트 모드로 바꿨어요. 음성을 다시 누르면 이어서 대화할 수 있어요.', 'info');
      return;
    }
    clearRelisten();
    relistenTimerRef.current = setTimeout(() => {
      relistenTimerRef.current = null;
      startListening();
    }, RELISTEN_MS);
  }, [clearRelisten, startListening, fallbackToText]);

  // 발화는 감지됐으나 인식 결과가 없음(nomatch) — 침묵과 구분해 재발화 안내 (B5).
  const onSpeechNoMatch = useCallback(() => {
    setVoiceHint('잘 알아듣지 못했어요. 조금만 더 크고 천천히 말씀해 주세요.');
  }, []);

  // 콜백 일체를 ref 로 묶어 recognizer 생성 시 한 번만 바인딩 (재생성 없이 최신 콜백 사용).
  const speechCbRef = useRef({ onSpeechStart, onSpeechResult, onSpeechError, onSpeechEnd, onSpeechNoMatch });
  useEffect(() => {
    speechCbRef.current = { onSpeechStart, onSpeechResult, onSpeechError, onSpeechEnd, onSpeechNoMatch };
  }, [onSpeechStart, onSpeechResult, onSpeechError, onSpeechEnd, onSpeechNoMatch]);

  // ──────────────────────────────────────────────
  // 모드 토글 핸들러 (음성 진입 = 사용자 제스처 → AudioContext 동기 unlock)
  // ──────────────────────────────────────────────
  const enableVoiceMode = useCallback(() => {
    if (!speechSupported) return;
    // ★ 사용자 제스처 안에서 동기 unlock (iOS 자동재생 보장 — handleSend 와 동일 패턴)
    ensureAudioContext();
    silentCyclesRef.current = 0; // 음성 모드 재진입 시 침묵 카운터 리셋
    startRetriesRef.current = 0;
    setVoiceHint(null);
    setInputMode('voice');
    inputModeRef.current = 'voice'; // 즉시 미러 (아래 startListening 이 최신 모드를 읽도록)
    // 작업 진행 중이 아니면 즉시 청취 시작 (재생 중이면 handleResponseEnded 가 이어받음).
    if (!currentJobIdRef.current) {
      startListening();
    }
  }, [speechSupported, ensureAudioContext, startListening]);

  const enableTextMode = useCallback(() => {
    setInputMode('text');
    inputModeRef.current = 'text';
    stopListening();
    setVoiceHint(null);
    setStatus('연결됨');
  }, [stopListening]);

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

    // 응답 영상 ended → ref 핸들러로 최신 콜백 사용 (음성 재청취 로직 포함).
    const responseVideo = responseRef.current;
    const onResponseEnded = () => handleResponseEndedRef.current();
    responseVideo?.addEventListener('ended', onResponseEnded);

    // WS 연결 (idempotent 핸들). ref 핸들러를 통해 최신 콜백 사용.
    wsHandleRef.current = wsConnect(sessionId, (msg) => onWsMessageRef.current(msg));

    // 음성 인식기 마운트 시 1회 생성 (StrictMode 이중 마운트에도 중복 생성 방지 — cleanup 에서 abort).
    // 콜백은 speechCbRef 를 통해 최신본을 사용한다.
    if (speechSupported && !recognizerRef.current) {
      recognizerRef.current = createRecognizer({
        lang: 'ko-KR',
        interimResults: true,
        onStart: () => speechCbRef.current.onSpeechStart(),
        onResult: (text, isFinal) => speechCbRef.current.onSpeechResult(text, isFinal),
        onError: (err) => speechCbRef.current.onSpeechError(err),
        onEnd: () => speechCbRef.current.onSpeechEnd(),
        onNoMatch: () => speechCbRef.current.onSpeechNoMatch(),
      });
    }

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

    // ── cleanup: ws/interval/blob/audio/recognizer 모두 정리 ──
    return () => {
      cancelled = true;
      idleA?.removeEventListener('ended', idleEndedHandler);
      idleB?.removeEventListener('ended', idleEndedHandler);
      responseVideo?.removeEventListener('ended', onResponseEnded);

      stopPolling();
      stopAudio();

      // 음성 인식기 중단 + 재청취·워치독 타이머 정리 (StrictMode-safe).
      if (relistenTimerRef.current !== null) {
        clearTimeout(relistenTimerRef.current);
        relistenTimerRef.current = null;
      }
      if (watchdogRef.current !== null) {
        clearTimeout(watchdogRef.current);
        watchdogRef.current = null;
      }
      if (recognizerRef.current) {
        recognizerRef.current.abort();
        recognizerRef.current = null;
      }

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
    stopListening(); // 음성 인식·재청취 타이머 정리
    if (wsHandleRef.current) {
      wsHandleRef.current.close();
      wsHandleRef.current = null;
    }
    navigate('/');
  }, [navigate, stopAudio, stopListening]);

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

      {/* 모드 토글 (음성/텍스트) — 음성 미지원 브라우저에서는 토글 숨김(텍스트 고정). */}
      {speechSupported && (
        <div className="flex items-center justify-center gap-2 px-4 pt-3 bg-white border-t border-slate-200">
          <button
            type="button"
            onClick={enableVoiceMode}
            aria-pressed={inputMode === 'voice'}
            className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
              inputMode === 'voice'
                ? 'bg-indigo-600 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            🎤 음성
          </button>
          <button
            type="button"
            onClick={enableTextMode}
            aria-pressed={inputMode === 'text'}
            className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
              inputMode === 'text'
                ? 'bg-indigo-600 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            ⌨️ 텍스트
          </button>
        </div>
      )}

      {/* 비보안 컨텍스트(http://<LAN IP> 등)에서는 브라우저가 마이크를 원천 차단 — 이유를 안내 (B3). */}
      {speechSupport === 'insecure-context' && (
        <p className="px-4 pt-3 bg-white border-t border-slate-200 text-center text-xs text-slate-400">
          🎤 음성 모드는 HTTPS 또는 localhost 접속에서만 사용할 수 있어요
        </p>
      )}

      {/* 입력 영역 — 음성 모드면 마이크 패널, 그 외(미지원 포함) 텍스트 입력폼 */}
      {speechSupported && inputMode === 'voice' ? (
        <div className="flex flex-col items-center gap-3 px-4 py-5 bg-white border-t border-slate-200">
          {/* 펄스 마이크 인디케이터 — 청취 중에만 ping 애니메이션 */}
          <div className="relative flex items-center justify-center w-16 h-16">
            {listening && (
              <span className="absolute inline-flex w-full h-full rounded-full bg-indigo-400 opacity-60 animate-ping" />
            )}
            <span
              className={`relative inline-flex items-center justify-center w-14 h-14 rounded-full text-2xl ${
                listening
                  ? 'bg-socall-gradient text-white shadow-glow animate-pulse'
                  : 'bg-slate-200 text-slate-500'
              }`}
            >
              🎤
            </span>
          </div>
          {/* 라이브 자막 — 중간 인식 결과 */}
          <p className="min-h-[1.5rem] text-center text-base text-slate-800 break-words">
            {interimText}
          </p>
          {/* 어르신 친화 안내 문구 — 무음/인식 실패 시 점검 힌트로 교체 (B4/B5) */}
          <p className={`text-center text-sm ${voiceHint ? 'text-amber-600' : 'text-slate-400'}`}>
            {voiceHint ?? '말씀하시면 자동으로 전달돼요'}
          </p>
        </div>
      ) : (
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
      )}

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

// 통화 화면 — 상태머신 조립 (TRD §5.4, WIREFRAMES §3).
//
// 준비: loading → preparing("전화 거는 중...") → ready | error, 세션 없음 → missing (LOG D24)
// 통화: IDLE ⇄ WAITING(llm → tts → video) → PLAYING → IDLE   (음성: LISTENING → WAITING → PLAYING → LISTENING)
// 역할 분담:
// - hooks/useSessionSocket  WS 1개 — session_state·job_stage·job_complete 를 각 훅에 나눠 준다
// - hooks/useSessionPrep    준비 상태(GET + WS + 2s 폴링)
// - hooks/useJobRunner      POST /api/message → 단계·완료 (+ 폴링 안전망), busy 판단
// - hooks/useVoiceInput     Web Speech 반-이중 루프 (B1~B5)
// - hooks/useWebAudio       응답 음성 재생 (AudioContext 는 제스처 안에서 동기 unlock)
// - components/VideoStage   idle 더블 버퍼 + 응답 영상 크로스페이드
// 이 파일은 화면 상태(status·loading·sending·messages·input)와 각 조각의 연결만 맡는다.

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import * as api from '@/lib/api';
import { getSpeechSupport } from '@/lib/speech';
import { clock, spokenDuration } from '@/lib/format';
import { useToast } from '@/components/Toast';
import VideoStage, { type VideoStageHandle } from '@/components/VideoStage';
import ChatLog, { type ChatMessage } from '@/components/ChatLog';
import CallStatusScreen from '@/components/CallStatusScreen';
import VoicePanel, { InsecureContextNotice, ModeToggle } from '@/components/VoicePanel';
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

  const speechSupport = getSpeechSupport(); // 'ok' | 'insecure-context' | 'no-api' (B3)
  const speechSupported = speechSupport === 'ok';

  const stageRef = useRef<VideoStageHandle>(null);
  const turnRef = useRef<{ userId: number; replyId: number | null } | null>(null); // 진행 중 턴의 말풍선
  const resumeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const audio = useWebAudio();
  const prep = useSessionPrep(sessionId);

  const appendMessage = useCallback((role: ChatMessage['role'], text: string) => {
    const id = chatMsgId++;
    setMessages((cur) => [...cur, { id, role, text }]);
    return id;
  }, []);

  const jobs = useJobRunner({
    sessionId,
    isWsOpen: () => socket.isOpen(),
    onStage: (stage, text) => {
      setStatus(STAGE_STATUS[stage] ?? '응답을 준비하고 있어요...');
      const turn = turnRef.current;
      if (text && turn && turn.replyId === null) turn.replyId = appendMessage('assistant', text); // 선표시
    },
    onDone: ({ videoUrl, audioUrl, responseText }) => {
      setLoading(false);
      setStatus('말하는 중...');
      const turn = turnRef.current;
      if (turn && turn.replyId === null && responseText) turn.replyId = appendMessage('assistant', responseText);
      turnRef.current = null;
      // 음성을 먼저 디코드해 두고 영상이 흐르기 시작하면(playing) 바로 소리를 낸다(LOG D25 A/V 싱크).
      // 영상 로딩은 그동안 병렬로 진행된다(gate 는 재생 시작만 늦춘다).
      let buffer: AudioBuffer | null = null;
      const gate = audio.loadAudio(audioUrl).then((b) => {
        buffer = b;
      });
      stageRef.current?.playResponse(
        videoUrl,
        () => {
          if (buffer) audio.playBuffer(buffer);
        },
        gate,
      );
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
          cur
            .filter((m) => m.id !== turn.replyId)
            .map((m) => (m.id === turn.userId ? { ...m, failed: true } : m)),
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
        setMessages((cur) => cur.map((m) => (m.id === retryId ? { ...m, failed: false } : m)));
      } else {
        userId = appendMessage('user', text);
        setInput('');
      }
      turnRef.current = { userId, replyId: null };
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
    const id = setInterval(() => setElapsed(Math.floor((Date.now() - (connectedAtRef.current ?? Date.now())) / 1000)), 1000);
    return () => clearInterval(id);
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

  const goHome = useCallback(() => {
    audio.stopAudio();
    voice.stop();
    jobs.close();
    socket.close();
    const startedAt = connectedAtRef.current;
    if (startedAt !== null) pushToast(`통화를 마쳤어요 · ${spokenDuration(Math.floor((Date.now() - startedAt) / 1000))}`, 'info');
    navigate('/');
  }, [audio, voice, jobs, socket, navigate, pushToast]);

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

  return (
    <section className="flex flex-col h-dvh max-w-lg mx-auto w-full">
      {/* 상단 — 누구와 · 통화 시간 (영상통화 앱의 통화 중 표시) */}
      <div className="flex items-center justify-between gap-3 px-4 h-12 flex-shrink-0 bg-slate-900 text-white">
        <span className="text-lg font-semibold truncate">{prep.info?.contact_name || '영상통화'}</span>
        <span className="text-lg tabular-nums text-white/80" aria-label={`통화 시간 ${spokenDuration(elapsed)}`}>
          {clock(elapsed)}
        </span>
      </div>
      <VideoStage
        ref={stageRef}
        loading={loading}
        onResponseEnded={handleResponseEnded}
        onResponseError={handleResponseError}
      />

      {/* 상태 바 */}
      <div
        className="flex items-center gap-2 px-4 py-2.5 bg-white border-t border-slate-200 text-base text-slate-700"
        aria-live="polite"
      >
        <span className={`w-2.5 h-2.5 rounded-full flex-shrink-0 ${loading ? 'bg-amber-400 animate-pulse' : 'bg-emerald-400'}`} />
        <span className="truncate">{status}</span>
      </div>

      <ChatLog messages={messages} onRetry={handleRetry} retryDisabled={sending} />

      {/* 음성 미지원 브라우저에서는 토글 숨김(텍스트 고정) */}
      {speechSupported && (
        <ModeToggle mode={voice.inputMode} onVoice={enableVoiceMode} onText={voice.enableText} />
      )}
      {speechSupport === 'insecure-context' && <InsecureContextNotice />}

      {speechSupported && voice.inputMode === 'voice' ? (
        <VoicePanel listening={voice.listening} interimText={voice.interimText} voiceHint={voice.voiceHint} />
      ) : (
        <TextInputBar value={input} onChange={setInput} onSubmit={handleSend} disabled={sending} />
      )}

      {/* 통화 종료 (2단계 확인) */}
      <div className="px-4 pb-4 bg-white">
        <button
          type="button"
          onClick={handleEndCall}
          aria-label={confirmEnd ? '한 번 더 누르면 통화가 끝나요' : '통화 종료'}
          className={`w-full min-h-14 rounded-full text-white font-semibold text-lg transition-colors ${
            confirmEnd ? 'bg-red-700 animate-pulse' : 'bg-red-500 hover:bg-red-600'
          }`}
        >
          {confirmEnd ? '한 번 더 누르면 통화가 끝나요' : '통화 종료'}
        </button>
      </div>
    </section>
  );
}

// 통화 화면 — 상태머신 조립 (TRD §5.4, WIREFRAMES §3).
//
// 상태머신: LOADING → IDLE ⇄ WAITING → PLAYING → IDLE   (음성: LISTENING → WAITING → PLAYING → LISTENING)
// 역할 분담(LOG D23):
// - components/VideoStage  idle 더블 버퍼 + 응답 영상 (forwardRef 핸들)
// - hooks/useWebAudio      응답 음성 재생 (AudioContext 는 제스처 안에서 동기 unlock)
// - hooks/useJobRunner     POST /api/message → WS job_complete (+ 폴링 안전망), busy 판단
// - hooks/useVoiceInput    Web Speech 반-이중 루프 (B1~B5)
// 이 파일은 화면 상태(status·loading·sending·messages·input)와 각 조각의 연결만 맡는다.

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import * as api from '@/lib/api';
import { getSpeechSupport } from '@/lib/speech';
import { useToast } from '@/components/Toast';
import VideoStage, { type VideoStageHandle } from '@/components/VideoStage';
import ChatLog, { type ChatMessage } from '@/components/ChatLog';
import VoicePanel, { InsecureContextNotice, ModeToggle } from '@/components/VoicePanel';
import TextInputBar from '@/components/TextInputBar';
import { useWebAudio } from '@/hooks/useWebAudio';
import { useJobRunner } from '@/hooks/useJobRunner';
import { useVoiceInput } from '@/hooks/useVoiceInput';

let chatMsgId = 1;

export default function CallPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const [status, setStatus] = useState('연결 중...');
  const [loading, setLoading] = useState(false); // 응답 준비 오버레이(WAITING)
  const [sending, setSending] = useState(false); // 전송 버튼 비활성(작업·재생 중)
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');

  const speechSupport = getSpeechSupport(); // 'ok' | 'insecure-context' | 'no-api' (B3)
  const speechSupported = speechSupport === 'ok';

  const stageRef = useRef<VideoStageHandle>(null);
  const audio = useWebAudio();

  const appendMessage = useCallback((role: ChatMessage['role'], text: string) => {
    setMessages((cur) => [...cur, { id: chatMsgId++, role, text }]);
  }, []);

  const jobs = useJobRunner({
    sessionId,
    onDone: ({ videoUrl, audioUrl, responseText }) => {
      setLoading(false);
      setStatus('말하는 중...');
      appendMessage('assistant', responseText);
      stageRef.current?.playResponse(videoUrl, () => void audio.playAudioFromUrl(audioUrl));
    },
    onError: (errText) => {
      setStatus('오류: ' + (errText || '알 수 없는 오류'));
      setLoading(false);
      setSending(false);
      pushToast(errText || '응답 생성 중 오류가 발생했습니다', 'error');
      voice.resume(); // 음성 모드였다면 다시 듣는다(예전엔 오류 뒤 마이크가 꺼진 채 멈췄다 — LOG D23)
    },
  });

  // 전송 핵심 — 텍스트 폼·음성 최종 결과 모두 이 경로.
  const submitText = useCallback(
    (raw: string) => {
      const text = raw.trim();
      if (!text || jobs.isBusy()) return; // 빈 텍스트·작업/재생 중이면 무시(중복 작업 금지)
      // ★ 사용자 제스처 컨텍스트에서 동기 unlock (await 이전). 음성은 모드 진입 제스처에서 이미 unlock 됨.
      audio.ensureAudioContext();
      if (!jobs.submit(text)) return;
      appendMessage('user', text);
      setInput('');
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

  // 응답 영상 종료 → IDLE 복귀 (음성 모드면 다시 듣기 — 반-이중)
  const handleResponseEnded = useCallback(() => {
    stageRef.current?.endResponse();
    audio.stopAudio();
    setStatus('연결됨');
    setSending(false);
    jobs.finish();
    voice.resume();
  }, [audio, jobs, voice]);

  // 음성 모드 진입 = 사용자 제스처 → AudioContext 동기 unlock 후 청취 시작
  const enableVoiceMode = useCallback(() => {
    audio.ensureAudioContext();
    voice.enableVoice();
  }, [audio, voice]);

  // 라이프사이클: idle 로드 + history (WS·recognizer·오디오는 각 훅이 스스로 정리)
  useEffect(() => {
    if (!sessionId) return;
    const ac = new AbortController();

    void (async () => {
      try {
        const data = await api.getIdle(sessionId);
        if (ac.signal.aborted) return;
        await stageRef.current?.loadIdle(data.idle_videos, ac.signal);
        if (ac.signal.aborted) return;
        setStatus('연결됨');
      } catch {
        if (!ac.signal.aborted) {
          setStatus('영상을 불러오지 못했습니다');
          pushToast('idle 영상을 불러오지 못했습니다', 'error');
        }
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
    // sessionId 만 의존 — 나머지는 안정 참조.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  const handleEndCall = useCallback(() => {
    audio.stopAudio();
    voice.stop();
    jobs.close();
    navigate('/');
  }, [audio, voice, jobs, navigate]);

  return (
    <section className="flex flex-col h-[calc(100dvh-3.5rem)] max-w-lg mx-auto w-full">
      <VideoStage ref={stageRef} loading={loading} onResponseEnded={handleResponseEnded} />

      {/* 상태 바 */}
      <div className="flex items-center gap-2 px-4 py-2 bg-white border-t border-slate-200 text-sm text-slate-600">
        <span className="w-2 h-2 rounded-full bg-emerald-400 flex-shrink-0" />
        <span className="truncate">{status}</span>
      </div>

      <ChatLog messages={messages} />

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

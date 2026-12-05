// 음성 입력 모드 — Web Speech API 반-이중 루프 (TRD §11, VOICE_TROUBLESHOOTING B1~B5).
//
// [듣기] 발화 → interim 자막 → 침묵으로 자동 종료(continuous=false) → onFinal(text)
//   → (작업·재생 중 마이크 OFF) → resume() 에서 다시 [듣기]
// - listening 은 onstart 로만 켠다(B1 — 낙관적 마킹 금지). start() 후 onstart 가 안 오면 워치독이 재시도.
// - 회복 불가 오류는 즉시 텍스트 모드로 폴백 + 원인 안내(B2). 무발화가 이어지면 점검 힌트(B4),
//   nomatch 는 재발화 안내(B5), 무발화 상한에서 텍스트 폴백.
// - recognizer 는 마운트 시 1회 생성하고 콜백은 ref 로 위임한다(StrictMode-safe, cleanup 에서 abort).
// - 이벤트·타이머 콜백이 최신 상태를 읽도록 모드·옵션은 ref 로 들고, 내부 함수는 모두 안정 참조다.
// - 음소거(LOG D29): 음성 모드 안에서만 의미가 있다. 음소거 중엔 듣지 않고(재생이 끝나도 다시 듣지 않음),
//   unmute() 로 다시 듣는다. 모드를 바꾸면(글자·폴백·음성 재진입) 음소거는 풀린다 — 음성을 다시 고르는 것이 "말하겠다"는 뜻이라서.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createRecognizer, micPermission, type SpeechHandle } from '@/lib/speech';

export type InputMode = 'text' | 'voice';

// 침묵으로 인식이 끝났을 때 재청취까지의 최소 간격 (타이트 무한루프 방지).
export const RELISTEN_MS = 400;
// 연속 무발화(침묵) 재청취 한도 — 초과 시 텍스트 모드로 폴백. 어르신이 자리를 비운 경우
// 마이크가 무한정 켜져 있지 않도록 하는 상한(대략 MAX_SILENT_CYCLES × (인식세션+0.4s)).
export const MAX_SILENT_CYCLES = 8;
// 무발화가 이 횟수에 이르면 폴백 전에 마이크 점검 힌트를 먼저 노출 (B4 — OS 가 무음 스트림을 주는
// 경우 "사용자 침묵"과 구분이 안 되므로 점검을 유도).
export const SILENT_HINT_CYCLES = 3;
// start() 후 onstart 미도착 감지 워치독 — Chrome 의 abort 직후 무성 시작 실패 경합 대응 (B1).
// 1초는 휴대폰에서 짧았다(권한 팝업·느린 Android 인식기 시작) → 2.5초 (LOG D27).
export const START_WATCHDOG_MS = 2500;
// 마이크 권한 팝업이 떠 있는 동안(prompt) 재시도 없이 기다리는 최대 횟수 — 약 60초 뒤 권한 안내로 폴백 (LOG D27).
export const MAX_PROMPT_WAITS = 24;
// 무성 시작 실패 연속 재시도 상한 — 초과 시 텍스트 모드 폴백.
export const MAX_START_RETRIES = 3;
export const MUTED_STATUS = '마이크를 껐어요'; // 다시 켜는 법은 자막 자리에 안내(CallCaptions)

// 회복 불가능한 인식 오류 → 즉시 루프 중단 + 원인별 안내 (B2). 코드별 메시지는
// VOICE_TROUBLESHOOTING §2 의 원인 분석과 1:1 대응한다.
export const FATAL_SPEECH_ERRORS: Record<string, string> = {
  'not-allowed': '마이크 사용이 허용되지 않았어요. 주소창 자물쇠에서 마이크를 허용해 주세요. 텍스트로 대화해요.',
  'service-not-allowed': '브라우저가 음성 인식 서비스를 허용하지 않아요. 텍스트로 대화해요.',
  network: '음성 인식 서버에 연결할 수 없어요 — 브라우저 음성 인식은 인터넷 연결이 필요해요. 텍스트로 대화해요.',
  'audio-capture': '마이크를 찾을 수 없어요. 마이크 연결과 입력 장치 설정을 확인해 주세요.',
  'language-not-supported': '이 브라우저는 한국어 음성 인식을 지원하지 않아요. 텍스트로 대화해요.',
};

type ToastKind = 'error' | 'info';

interface Options {
  /** getSpeechSupport() === 'ok' */
  supported: boolean;
  /** 작업 진행·응답 재생 중이면 true — 그동안 마이크를 켜지 않는다(에코 방지, FR-28). */
  isBusy: () => boolean;
  /** 확정 인식 텍스트(턴 종료). */
  onFinal: (text: string) => void;
  setStatus: (status: string) => void;
  pushToast: (message: string, kind?: ToastKind) => void;
}

export interface VoiceInput {
  inputMode: InputMode;
  listening: boolean;
  interimText: string;
  voiceHint: string | null;
  /** 음성 모드에서 마이크를 끈 상태(LOG D29) — 음성 모드가 아니면 항상 false */
  muted: boolean;
  /** 음성 모드 진입. 호출부가 같은 제스처 안에서 AudioContext 를 먼저 unlock 한다. */
  enableVoice: () => void;
  enableText: () => void;
  /** 음성 모드에서 마이크 끄기/다시 켜기. 음성 모드가 아니면 아무것도 하지 않는다. */
  mute: () => void;
  unmute: () => void;
  /** 응답 재생이 끝났을 때 — 음성 모드면(음소거가 아니면) 다시 듣는다. */
  resume: () => void;
  /** 인식·타이머 정리(통화 종료). */
  stop: () => void;
}

export function useVoiceInput(options: Options): VoiceInput {
  const optsRef = useRef(options);
  optsRef.current = options;

  const [inputMode, setInputMode] = useState<InputMode>('text');
  const [listening, setListening] = useState(false);
  const [interimText, setInterimText] = useState('');
  const [voiceHint, setVoiceHint] = useState<string | null>(null);
  const [muted, setMutedState] = useState(false);

  const recognizerRef = useRef<SpeechHandle | null>(null);
  const modeRef = useRef<InputMode>('text'); // 콜백에서 읽는 현재 모드(상태 미러, 즉시 갱신)
  const mutedRef = useRef(false); // 음소거 상태 미러(콜백용)
  const relistenTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const watchdogRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sawFinalRef = useRef(false); // 직전 인식 세션에서 최종 결과를 받았는지 (침묵 종료 판별)
  const silentCyclesRef = useRef(0); // 연속 무발화 재청취 횟수
  const startRetriesRef = useRef(0); // 무성 시작 실패 연속 재시도 횟수

  const setMuted = useCallback((on: boolean) => {
    mutedRef.current = on;
    setMutedState(on);
  }, []);

  // 모드가 바뀌면 음소거는 풀린다(글자로 갔다가 음성을 다시 고르면 바로 듣는다 — LOG D29).
  const setMode = useCallback(
    (mode: InputMode) => {
      modeRef.current = mode;
      setInputMode(mode);
      setMuted(false);
    },
    [setMuted],
  );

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

  // 음성 모드 중단 + 텍스트 모드 전환 공통 경로 (회복 불가 오류·무발화 상한·시작 실패 상한)
  const fallbackToText = useCallback(
    (message: string, kind: ToastKind = 'error') => {
      sawFinalRef.current = true; // onend 의 재청취 차단
      clearRelisten();
      clearWatchdog();
      startRetriesRef.current = 0;
      silentCyclesRef.current = 0;
      recognizerRef.current?.abort();
      setListening(false);
      setInterimText('');
      setVoiceHint(null);
      setMode('text');
      if (!optsRef.current.isBusy()) optsRef.current.setStatus('연결됨'); // 응답 대기 문구는 덮지 않는다(리뷰 D29)
      optsRef.current.pushToast(message, kind);
    },
    [clearRelisten, clearWatchdog, setMode],
  );

  // 청취 시작 (반-이중: 작업·재생 중이거나 음성 모드가 아니면 금지)
  const startListening = useCallback(() => {
    if (modeRef.current !== 'voice' || mutedRef.current) return;
    if (optsRef.current.isBusy()) return;
    if (!recognizerRef.current) return;
    clearRelisten();
    clearWatchdog();
    sawFinalRef.current = false;
    setInterimText('');
    optsRef.current.setStatus('마이크 준비 중...');
    recognizerRef.current.start(); // idempotent — listening UI 는 onstart 에서 켠다
    // onstart 워치독 (B1): Chrome 은 abort() 직후의 start() 가 예외도 이벤트도 없이 실패할 수
    // 있다(winding-down 경합). 실제 onstart 미도착을 감지해 재시도한다.
    let promptWaits = 0;
    const stillWaiting = () =>
      !recognizerRef.current?.isListening() &&
      modeRef.current === 'voice' &&
      !mutedRef.current &&
      !optsRef.current.isBusy();
    const arm = () => {
      watchdogRef.current = setTimeout(() => {
        watchdogRef.current = null;
        if (!stillWaiting()) return; // 정상 시작됨 / 모드 전환 / 작업 중
        void micPermission().then((perm) => {
          if (!stillWaiting() || watchdogRef.current !== null) return;
          // 휴대폰 첫 사용: 권한 팝업이 떠 있으면 onstart 는 허용 뒤에 온다 — abort 하면 팝업이 닫히므로 기다린다 (LOG D27)
          if (perm === 'prompt' && promptWaits < MAX_PROMPT_WAITS) {
            promptWaits += 1;
            optsRef.current.setStatus('마이크 사용을 허용해 주세요');
            arm();
            return;
          }
          if (perm === 'denied' || perm === 'prompt') {
            fallbackToText(FATAL_SPEECH_ERRORS['not-allowed']);
            return;
          }
          startRetriesRef.current += 1;
          if (startRetriesRef.current >= MAX_START_RETRIES) {
            fallbackToText('음성 인식을 시작하지 못했어요. 텍스트로 대화해요. (새로고침 후 다시 시도해 보세요)');
            return;
          }
          recognizerRef.current?.abort(); // 엔진 상태 리셋 후 재시도
          startListeningRef.current();
        });
      }, START_WATCHDOG_MS);
    };
    arm();
  }, [clearRelisten, clearWatchdog, fallbackToText]);
  // 워치독·재청취 타이머가 자기참조 의존성 없이 최신 startListening 을 부르도록.
  const startListeningRef = useRef(startListening);
  startListeningRef.current = startListening;

  const stop = useCallback(() => {
    clearRelisten();
    clearWatchdog();
    recognizerRef.current?.abort();
    setListening(false);
    setInterimText('');
  }, [clearRelisten, clearWatchdog]);

  // ── recognizer 콜백 ──
  const onSpeechStart = useCallback(() => {
    clearWatchdog();
    startRetriesRef.current = 0;
    if (modeRef.current !== 'voice' || mutedRef.current) {
      recognizerRef.current?.abort(); // 시작 직전 모드가 바뀌었거나 음소거한 경합 — 즉시 중단
      return;
    }
    setListening(true);
    optsRef.current.setStatus('듣고 있어요...');
  }, [clearWatchdog]);

  const onSpeechResult = useCallback((text: string, isFinal: boolean) => {
    if (modeRef.current !== 'voice' || mutedRef.current) return; // 음소거 직전 말은 보내지 않는다
    setVoiceHint(null); // 결과가 온다 = 마이크·인식 체인 정상 → 점검 힌트 해제
    if (!isFinal) {
      setInterimText(text); // 중간 결과 → 라이브 자막만
      return;
    }
    if (optsRef.current.isBusy()) return; // 이미 작업 진행 중 → 중복 전송 방지
    // 턴 종료: stop() 대신 abort() — 버퍼 flush 로 2차 isFinal 이 들어와 중복 POST 되는 창을 닫는다.
    sawFinalRef.current = true;
    silentCyclesRef.current = 0;
    recognizerRef.current?.abort();
    setListening(false);
    setInterimText('');
    optsRef.current.onFinal(text);
  }, []);

  const onSpeechError = useCallback(
    (err: string) => {
      clearRelisten();
      clearWatchdog();
      setListening(false);
      setInterimText('');
      if (mutedRef.current) return; // 음소거로 멈춘 뒤 오는 오류 — 실제 문제라면 해제할 때 다시 난다(리뷰 D29)
      const fatal = FATAL_SPEECH_ERRORS[err];
      if (fatal) {
        fallbackToText(fatal); // 권한 거부·network·장치 없음 등 (B2)
        return;
      }
      if (err === 'no-speech' || err === 'aborted') return; // 일시적 → onend 의 재청취 로직이 처리
      optsRef.current.pushToast('음성 인식에 문제가 있어요: ' + err, 'error');
    },
    [clearRelisten, clearWatchdog, fallbackToText],
  );

  const onSpeechEnd = useCallback(() => {
    setListening(false);
    // 최종 결과 없이 침묵으로 종료됐고, 여전히 음성 모드·작업 없음이면 재청취 (대기 유지).
    if (sawFinalRef.current) return;
    if (modeRef.current !== 'voice' || mutedRef.current) return;
    if (optsRef.current.isBusy()) return;
    silentCyclesRef.current += 1;
    if (silentCyclesRef.current >= SILENT_HINT_CYCLES) {
      setVoiceHint('소리가 들리지 않아요 — 마이크 연결과 시스템 마이크 권한을 확인해 주세요'); // B4
    }
    if (silentCyclesRef.current >= MAX_SILENT_CYCLES) {
      fallbackToText('한동안 말씀이 없어 텍스트 모드로 바꿨어요. 음성을 다시 누르면 이어서 대화할 수 있어요.', 'info');
      return;
    }
    clearRelisten();
    relistenTimerRef.current = setTimeout(() => {
      relistenTimerRef.current = null;
      startListeningRef.current();
    }, RELISTEN_MS);
  }, [clearRelisten, fallbackToText]);

  // 발화는 감지됐으나 인식 결과가 없음(nomatch) — 침묵과 구분해 재발화 안내 (B5).
  const onSpeechNoMatch = useCallback(() => {
    setVoiceHint('잘 알아듣지 못했어요. 조금만 더 크고 천천히 말씀해 주세요.');
  }, []);

  const speechCbRef = useRef({ onSpeechStart, onSpeechResult, onSpeechError, onSpeechEnd, onSpeechNoMatch });
  speechCbRef.current = { onSpeechStart, onSpeechResult, onSpeechError, onSpeechEnd, onSpeechNoMatch };

  // recognizer 마운트 시 1회 생성 (StrictMode 이중 마운트에도 cleanup 의 abort+null 로 중복 없음)
  const { supported } = options;
  useEffect(() => {
    if (!supported) return;
    if (!recognizerRef.current) {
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
    return () => {
      clearRelisten();
      clearWatchdog();
      recognizerRef.current?.abort();
      recognizerRef.current = null;
    };
  }, [supported, clearRelisten, clearWatchdog]);

  const enableVoice = useCallback(() => {
    if (!optsRef.current.supported) return;
    silentCyclesRef.current = 0; // 재진입 시 침묵 카운터 리셋
    startRetriesRef.current = 0;
    setVoiceHint(null);
    setMode('voice');
    // 작업·재생 중이 아니면 즉시 청취 (재생 중이면 resume() 이 이어받음)
    if (!optsRef.current.isBusy()) startListening();
  }, [setMode, startListening]);

  const enableText = useCallback(() => {
    setMode('text');
    stop();
    setVoiceHint(null);
    // 응답을 기다리는 중이면 단계 문구("생각하고 있어요...")를 덮지 않는다(리뷰 D28 → D29)
    if (!optsRef.current.isBusy()) optsRef.current.setStatus('연결됨');
  }, [setMode, stop]);

  // 음소거 — 듣던 중이면 그 말은 버리고(abort) 재청취 타이머도 멈춘다. 작업 중이면 단계 문구를 덮지 않는다.
  const mute = useCallback(() => {
    if (modeRef.current !== 'voice' || mutedRef.current) return;
    setMuted(true);
    sawFinalRef.current = true; // onend 의 재청취 차단
    silentCyclesRef.current = 0;
    startRetriesRef.current = 0;
    // 시작을 기다리는 중(권한 팝업일 수 있음)이면 abort 하지 않는다 — abort 는 팝업을 닫는다(D27, 리뷰 D29).
    // 늦게 오는 onstart 는 onSpeechStart 가 음소거를 보고 abort 한다.
    const startPending = watchdogRef.current !== null && !recognizerRef.current?.isListening();
    clearRelisten();
    clearWatchdog();
    if (!startPending) recognizerRef.current?.abort();
    setListening(false);
    setInterimText('');
    setVoiceHint(null);
    if (!optsRef.current.isBusy()) optsRef.current.setStatus(MUTED_STATUS);
  }, [setMuted, clearRelisten, clearWatchdog]);

  // 음소거 풀기 — 작업·재생 중이면 끝난 뒤 resume() 이 듣기 시작한다.
  const unmute = useCallback(() => {
    if (modeRef.current !== 'voice' || !mutedRef.current) return;
    setMuted(false);
    silentCyclesRef.current = 0;
    startRetriesRef.current = 0;
    setVoiceHint(null);
    if (!optsRef.current.isBusy()) startListening();
  }, [setMuted, startListening]);

  const resume = useCallback(() => {
    if (modeRef.current !== 'voice') return;
    if (mutedRef.current) {
      optsRef.current.setStatus(MUTED_STATUS); // 응답이 끝나도 다시 듣지 않는다 — 음소거임을 알린다
      return;
    }
    startListening();
  }, [startListening]);

  return useMemo(
    () => ({
      inputMode,
      listening,
      interimText,
      voiceHint,
      muted,
      enableVoice,
      enableText,
      mute,
      unmute,
      resume,
      stop,
    }),
    [inputMode, listening, interimText, voiceHint, muted, enableVoice, enableText, mute, unmute, resume, stop],
  );
}

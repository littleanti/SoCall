// Web Speech API 캡슐화 (Phase 6 음성통화 · WIREFRAMES §3b / TRD §11).
//
// - STT 는 브라우저 내장 webkitSpeechRecognition (결정 A). 백엔드는 변경 없음 — 인식된 텍스트는
//   기존 POST /api/message 경로로 그대로 흘러간다.
// - createRecognizer 는 lib/ws.ts 의 connect 패턴을 미러링: 핸들을 반환하고 start/stop/abort 는 idempotent.
// - continuous=false 가 기본 — 사용자가 말을 멈추면 인식이 자동 종료되어 턴 테이킹 VAD 처럼 동작한다.

/** SpeechRecognition 생성자가 있으면 true (표준 또는 webkit 프리픽스). */
export function isSpeechSupported(): boolean {
  return typeof window !== 'undefined' && !!(window.SpeechRecognition || window.webkitSpeechRecognition);
}

export interface SpeechHandle {
  /** 인식 시작. 이미 실행 중이면 무시(idempotent). */
  start(): void;
  /** 인식 정상 종료(여태 모은 결과는 onresult 로 흘러나옴). idempotent. */
  stop(): void;
  /** 인식 즉시 중단(결과 버림). idempotent. */
  abort(): void;
  /** 실제 실행 중인지 여부. */
  isListening(): boolean;
}

export interface RecognizerOptions {
  lang?: string;
  interimResults?: boolean;
  /** 최종/중간 텍스트 콜백. isFinal=true 면 턴 종료된 확정 텍스트. */
  onResult: (text: string, isFinal: boolean) => void;
  /** onerror.error 코드 그대로 전달 (예: 'not-allowed', 'no-speech', 'audio-capture', 'network'). */
  onError: (err: string) => void;
  /** 인식 세션 종료(침묵으로 자동 종료 포함) 시 1회 호출. */
  onEnd: () => void;
}

/**
 * SpeechRecognition 인스턴스를 만들고 핸들을 반환한다.
 * 기본값: lang 'ko-KR', interimResults true, continuous false(턴 테이킹).
 */
export function createRecognizer(opts: RecognizerOptions): SpeechHandle {
  const Ctor = (typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition)) || null;

  // 미지원 환경이면 no-op 핸들 반환 (호출부가 isSpeechSupported 로 걸러주지만 방어적으로).
  if (!Ctor) {
    return {
      start: () => {},
      stop: () => {},
      abort: () => {},
      isListening: () => false,
    };
  }

  const recognition = new Ctor();
  recognition.lang = opts.lang ?? 'ko-KR';
  recognition.interimResults = opts.interimResults ?? true;
  recognition.continuous = false; // 침묵 시 자동 종료 → onend (턴 테이킹 VAD)
  recognition.maxAlternatives = 1;

  let listening = false; // 실제 실행 상태 (onstart/onend 로 동기화)

  recognition.onstart = () => {
    listening = true;
  };

  recognition.onresult = (event: SpeechRecognitionEvent) => {
    // resultIndex 부터 누적해 현재 인식 텍스트를 구성. isFinal 인 결과가 있으면 확정으로 본다.
    let interim = '';
    let final = '';
    for (let i = event.resultIndex; i < event.results.length; i++) {
      const result = event.results[i];
      const transcript = result[0]?.transcript ?? '';
      if (result.isFinal) {
        final += transcript;
      } else {
        interim += transcript;
      }
    }
    if (final) {
      opts.onResult(final.trim(), true);
    } else if (interim) {
      opts.onResult(interim.trim(), false);
    }
  };

  recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
    opts.onError(event.error);
  };

  recognition.onend = () => {
    listening = false;
    opts.onEnd();
  };

  return {
    start: () => {
      if (listening) return; // 이미 실행 중 → 무시
      try {
        recognition.start();
        // onstart 가 비동기로 늦게 올 수 있어 낙관적으로 표시 (start() 가 던지면 catch 에서 되돌림 불필요 — listening 은 false 유지).
        listening = true;
      } catch {
        // SpeechRecognition.start() 는 이미 시작됐으면 InvalidStateError 를 던진다 — 삼킨다.
      }
    },
    stop: () => {
      if (!listening) return;
      try {
        recognition.stop();
      } catch {
        // noop
      }
    },
    abort: () => {
      try {
        recognition.abort();
      } catch {
        // noop
      }
      listening = false;
    },
    isListening: () => listening,
  };
}

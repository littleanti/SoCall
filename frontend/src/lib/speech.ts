// Web Speech API 캡슐화 (Phase 6 음성통화 · WIREFRAMES §3b / TRD §11 / VOICE_TROUBLESHOOTING.md).
//
// - STT 는 브라우저 내장 webkitSpeechRecognition (결정 A). 백엔드는 변경 없음 — 인식된 텍스트는
//   기존 POST /api/message 경로로 그대로 흘러간다.
// - createRecognizer 는 lib/ws.ts 의 connect 패턴을 미러링: 핸들을 반환하고 start/stop/abort 는 idempotent.
// - continuous=false 가 기본 — 사용자가 말을 멈추면 인식이 자동 종료되어 턴 테이킹 VAD 처럼 동작한다.
// - listening 은 onstart 이벤트로만 true 가 된다(낙관적 마킹 금지 — VOICE_TROUBLESHOOTING B1).
//   Chrome 은 abort() 직후의 start() 가 예외도 이벤트도 없이 실패할 수 있어(winding-down 경합),
//   호출부(CallPage)가 onStart 미도착을 워치독으로 감지해 재시도한다.

/** 음성 모드 사용 가능 여부의 세분화된 사유. */
export type SpeechSupport = 'ok' | 'insecure-context' | 'no-api';

/**
 * 음성 인식 지원 상태를 판별한다.
 * - 'no-api': SpeechRecognition 생성자 없음 (Firefox 등) → 토글 숨김.
 * - 'insecure-context': 생성자는 있으나 비보안 origin (http://<LAN IP>:8000 등) — 브라우저가
 *   마이크를 원천 차단해 동작 불가 (VOICE_TROUBLESHOOTING 원인 ①/B3). localhost 는 보안 컨텍스트.
 * - 'ok': 사용 가능.
 */
export function getSpeechSupport(): SpeechSupport {
  if (typeof window === 'undefined' || !(window.SpeechRecognition || window.webkitSpeechRecognition)) {
    return 'no-api';
  }
  if (window.isSecureContext === false) return 'insecure-context';
  return 'ok';
}

/** SpeechRecognition 을 실제 사용할 수 있으면 true (생성자 존재 + 보안 컨텍스트). */
export type MicPermission = 'granted' | 'denied' | 'prompt' | 'unknown';

/** 마이크 권한 상태 (Permissions API). 미지원·조회 실패면 'unknown' — 휴대폰 권한 팝업 대기 판단용 (LOG D27). */
export async function micPermission(): Promise<MicPermission> {
  try {
    const status = await navigator.permissions?.query({ name: 'microphone' as PermissionName });
    const state = status?.state;
    return state === 'granted' || state === 'denied' || state === 'prompt' ? state : 'unknown';
  } catch {
    return 'unknown';
  }
}

export function isSpeechSupported(): boolean {
  return getSpeechSupport() === 'ok';
}

export interface SpeechHandle {
  /** 인식 시작. 이미 실행 중이면 무시(idempotent). 성공 여부는 onStart 도착으로 판단한다. */
  start(): void;
  /** 인식 정상 종료(여태 모은 결과는 onresult 로 흘러나옴). idempotent. */
  stop(): void;
  /** 인식 즉시 중단(결과 버림). idempotent. */
  abort(): void;
  /** 실제 실행 중인지 여부 (onstart/onend 이벤트 기준 — 낙관적 마킹 없음). */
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
  /** 인식이 실제로 시작됐을 때(onstart) 호출. listening UI 표시는 여기서 켠다. */
  onStart?: () => void;
  /** 발화는 감지됐으나 인식 결과가 없을 때(nomatch). 침묵과 구분해 재발화를 안내할 수 있다. */
  onNoMatch?: () => void;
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

  let listening = false; // 실제 실행 상태 — onstart/onend 이벤트로만 갱신 (B1: 낙관적 마킹 금지)

  recognition.onstart = () => {
    listening = true;
    console.debug('[SoCall][speech] onstart');
    opts.onStart?.();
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

  recognition.onnomatch = () => {
    console.debug('[SoCall][speech] onnomatch');
    opts.onNoMatch?.();
  };

  recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
    // 오류 코드만 로그 — 발화 내용·키는 절대 기록하지 않는다(NFR-3). 트리아지용(VOICE_TROUBLESHOOTING §4).
    console.warn('[SoCall][speech] onerror:', event.error);
    opts.onError(event.error);
  };

  recognition.onend = () => {
    listening = false;
    console.debug('[SoCall][speech] onend');
    opts.onEnd();
  };

  return {
    start: () => {
      if (listening) return; // 이미 실행 중 → 무시
      try {
        recognition.start();
        // listening 은 onstart 에서만 true 가 된다. start() 가 조용히 실패하면(winding-down)
        // onstart 가 오지 않고 isListening() 이 false 로 남아 호출부 워치독이 감지한다.
      } catch {
        // SpeechRecognition.start() 는 이미 시작됐으면 InvalidStateError 를 던진다 — 삼킨다.
        console.warn('[SoCall][speech] start() threw (이미 시작됨/winding-down)');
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

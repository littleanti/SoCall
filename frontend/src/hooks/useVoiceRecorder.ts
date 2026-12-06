// 목소리 바로 녹음 — MediaRecorder (LOG D33). 새 연락처 ③ 단계에서 파일 고르기 옆에 쓴다.
//
// - start() 는 클릭 핸들러 안에서 getUserMedia 를 await 없이 바로 부른다 — 브라우저가 사용자 제스처로 본다.
// - 목소리 복제 참고 음성이라 echoCancellation 은 끈다(켜면 소리가 얇아진다). 잡음 억제·자동 음량은 켠다.
// - 결과는 녹음기가 고른 형식 그대로(webm·m4a·ogg) File 로 넘긴다 — 서버가 ffmpeg 로 읽으니 변환하지 않는다.
// - 마이크는 끝내기·그만두기·오류·언마운트 어디서든 반드시 놓는다. 시도마다 번호(sessionRef)를 매겨,
//   getUserMedia 가 늦게 끝나거나 onstop 이 늦게 와도 지난 시도라면 트랙만 끄고 아무것도 하지 않는다
//   (StrictMode 이중 마운트·단계 이동 중 취소 대응).

import { useCallback, useEffect, useRef, useState } from 'react';

export type RecorderState = 'idle' | 'starting' | 'recording';

const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];
const TICK_MS = 250;

const MSG_TOO_SHORT = '조금 더 길게 녹음해 주세요. 10초쯤이 좋아요.';
const MSG_DENIED = '마이크를 쓸 수 없어요. 브라우저에서 마이크를 허용한 뒤 다시 눌러 주세요.';
const MSG_NO_DEVICE = '마이크를 찾지 못했어요. 녹음 파일을 골라 주세요.';
const MSG_START_FAILED = '녹음을 시작하지 못했어요. 녹음 파일을 골라 주세요.';
const MSG_EMPTY = '녹음된 소리가 없어요. 다시 녹음하거나 녹음 파일을 골라 주세요.';
const MSG_BROKEN = '녹음이 중간에 멈췄어요. 다시 녹음하거나 녹음 파일을 골라 주세요.';

/** 이 주소·브라우저에서 바로 녹음할 수 있는지 — 보안 출처(https·localhost)가 아니면 getUserMedia 가 없다. */
export function recorderSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    window.isSecureContext &&
    typeof navigator.mediaDevices?.getUserMedia === 'function' &&
    typeof MediaRecorder !== 'undefined'
  );
}

function pickMimeType(): string {
  if (typeof MediaRecorder.isTypeSupported !== 'function') return '';
  return MIME_CANDIDATES.find((t) => MediaRecorder.isTypeSupported(t)) ?? ''; // 없으면 브라우저 기본값
}

function extensionFor(mime: string): string {
  if (mime.includes('mp4') || mime.includes('aac')) return 'm4a';
  if (mime.includes('ogg')) return 'ogg';
  return 'webm';
}

function startErrorMessage(err: unknown): string {
  const name = (err as { name?: string } | null)?.name ?? '';
  if (name === 'NotAllowedError' || name === 'PermissionDeniedError' || name === 'SecurityError') return MSG_DENIED;
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError') return MSG_NO_DEVICE;
  return MSG_START_FAILED;
}

const stopTracks = (stream: MediaStream) => stream.getTracks().forEach((t) => t.stop());

interface Options {
  /** 이보다 짧게 끝내면 버리고 onError(다시 녹음 안내). */
  minSeconds: number;
  /** 이 길이가 되면 저절로 끝낸다. */
  maxSeconds: number;
  /** 녹음 결과 — seconds 는 반올림한 길이. */
  onDone: (file: File, seconds: number) => void;
  onError: (message: string) => void;
}

export interface VoiceRecorder {
  state: RecorderState;
  /** 녹음한 시간(초, 내림) — 화면 표시용. */
  seconds: number;
  /** 클릭 핸들러 안에서 동기로 부른다(await 이전). 이미 녹음 중이면 무시. */
  start: () => void;
  /** 녹음을 끝내고 결과를 onDone 으로 넘긴다. 마이크를 켜는 중이면 cancel 과 같다. */
  stop: () => void;
  /** 녹음을 버리고 마이크를 놓는다(알림 없음). */
  cancel: () => void;
}

export function useVoiceRecorder(options: Options): VoiceRecorder {
  const optsRef = useRef(options);
  optsRef.current = options;

  const [state, setState] = useState<RecorderState>('idle');
  const [seconds, setSeconds] = useState(0);

  const stateRef = useRef<RecorderState>('idle'); // 핸들러가 즉시 읽는 상태 미러
  const sessionRef = useRef(0); // 시도 번호 — 올라가면 지난 시도의 늦은 결과는 버린다
  const streamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startedAtRef = useRef(0);
  const stoppedMsRef = useRef<number | null>(null); // stop() 을 누른 시점까지의 길이(ms)

  const setRecState = useCallback((next: RecorderState) => {
    stateRef.current = next;
    setState(next);
  }, []);

  // 타이머·녹음기·마이크를 모두 정리한다. 녹음기 핸들러를 먼저 떼므로 onstop 결과는 나오지 않는다.
  const release = useCallback(() => {
    if (timerRef.current !== null) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    const rec = recorderRef.current;
    recorderRef.current = null;
    if (rec) {
      rec.ondataavailable = null;
      rec.onstop = null;
      rec.onerror = null;
      if (rec.state !== 'inactive') {
        try {
          rec.stop();
        } catch {
          // 이미 멈춘 녹음기
        }
      }
    }
    if (streamRef.current) stopTracks(streamRef.current);
    streamRef.current = null;
  }, []);

  const cancel = useCallback(() => {
    sessionRef.current += 1; // 아직 끝나지 않은 getUserMedia 는 결과가 와도 트랙만 끈다
    release();
    if (stateRef.current !== 'idle') {
      setRecState('idle');
      setSeconds(0);
    }
  }, [release, setRecState]);

  const fail = useCallback(
    (message: string) => {
      cancel();
      optsRef.current.onError(message);
    },
    [cancel],
  );

  const stop = useCallback(() => {
    if (stateRef.current === 'starting') {
      cancel();
      return;
    }
    const rec = recorderRef.current;
    if (stateRef.current !== 'recording' || !rec || rec.state === 'inactive' || stoppedMsRef.current !== null) return;
    stoppedMsRef.current = performance.now() - startedAtRef.current;
    if (timerRef.current !== null) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    try {
      rec.stop(); // 결과는 onstop 에서
    } catch {
      fail(MSG_BROKEN);
    }
  }, [cancel, fail]);

  // 타이머가 최신 stop 을 부르도록
  const stopRef = useRef(stop);
  stopRef.current = stop;

  const start = useCallback(() => {
    if (stateRef.current !== 'idle') return;
    if (!recorderSupported()) {
      optsRef.current.onError(MSG_START_FAILED);
      return;
    }
    const session = ++sessionRef.current;
    setRecState('starting');
    setSeconds(0);
    stoppedMsRef.current = null;

    let pending: Promise<MediaStream>;
    try {
      // await 없이 바로 — 사용자 제스처 안에서 불러야 권한 팝업이 뜬다
      pending = navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: false, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      fail(startErrorMessage(err)); // 일부 브라우저는 동기로 던진다
      return;
    }

    pending.then(
      (stream) => {
        if (session !== sessionRef.current) {
          stopTracks(stream); // 기다리는 사이 취소·언마운트됨 — 마이크만 바로 놓는다
          return;
        }
        streamRef.current = stream;
        const mimeType = pickMimeType();
        let rec: MediaRecorder;
        try {
          rec = new MediaRecorder(stream, { ...(mimeType ? { mimeType } : {}), audioBitsPerSecond: 128000 });
        } catch {
          fail(MSG_START_FAILED);
          return;
        }
        const chunks: Blob[] = [];
        rec.ondataavailable = (e) => {
          if (e.data && e.data.size > 0) chunks.push(e.data);
        };
        rec.onerror = () => {
          if (session === sessionRef.current) fail(MSG_BROKEN);
        };
        // stop() 을 눌렀을 때도, 마이크가 빠져 저절로 멈췄을 때도 여기로 온다.
        rec.onstop = () => {
          stopTracks(stream);
          if (session !== sessionRef.current) return;
          const elapsedMs = stoppedMsRef.current ?? performance.now() - startedAtRef.current;
          const type = rec.mimeType || mimeType || chunks[0]?.type || 'audio/webm';
          release();
          setRecState('idle');
          setSeconds(0);
          if (elapsedMs < optsRef.current.minSeconds * 1000) {
            optsRef.current.onError(MSG_TOO_SHORT);
            return;
          }
          const blob = new Blob(chunks, { type });
          if (blob.size === 0) {
            optsRef.current.onError(MSG_EMPTY);
            return;
          }
          const file = new File([blob], `recording.${extensionFor(type)}`, { type });
          optsRef.current.onDone(file, Math.max(1, Math.round(elapsedMs / 1000)));
        };
        recorderRef.current = rec;
        try {
          rec.start(); // 한 덩어리로 받는다 — 조각 이어 붙이기는 브라우저마다 다르게 깨질 수 있다
        } catch {
          fail(MSG_START_FAILED);
          return;
        }
        startedAtRef.current = performance.now();
        setRecState('recording');
        timerRef.current = setInterval(() => {
          const elapsedMs = performance.now() - startedAtRef.current;
          setSeconds(Math.floor(elapsedMs / 1000));
          if (elapsedMs >= optsRef.current.maxSeconds * 1000) stopRef.current();
        }, TICK_MS);
      },
      (err) => {
        if (session === sessionRef.current) fail(startErrorMessage(err));
      },
    );
  }, [fail, release, setRecState]);

  // 화면이 가려지면(다른 앱·탭) 녹음을 바로 끝낸다 — 뒤에 숨은 탭은 타이머가 느려져 maxSeconds 를 넘길 수 있다.
  // 보통 끝내기와 같은 길이라 녹음한 만큼은 남고, 너무 짧으면 minSeconds 안내가 나간다.
  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden && stateRef.current === 'recording') stopRef.current();
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, []);

  // 페이지를 떠나면 녹음을 버리고 마이크를 놓는다. 상태는 건드리지 않는다(언마운트 중).
  useEffect(
    () => () => {
      sessionRef.current += 1;
      release();
      stateRef.current = 'idle';
    },
    [release],
  );

  return { state, seconds, start, stop, cancel };
}

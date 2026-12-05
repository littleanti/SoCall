// 응답 음성 재생 — Web Audio (TRD §5.3/§5.4).
//
// 영상은 항상 muted(모바일 자동재생 보장)이고 소리는 여기서 따로 낸다.
// 응답은 조각으로 온다(LOG D30): 조각 N 이 소리 나는 동안 N+1 을 받아 디코드해 둔다 — loadAudio 는 지금 소리를
// 멈추지 않고, playBuffer 는 이전 소리만 멈춘다. 디코드 무효화는 공개 stopAudio()(턴 끝·통화 종료)만 한다.
// AudioContext 는 반드시 사용자 제스처(전송·음성 모드 진입) 안에서 동기로 만들거나 resume 해야
// iOS 가 막지 않는다 — useEffect 에서 만들지 않는다.

import { useCallback, useEffect, useMemo, useRef } from 'react';

export interface WebAudio {
  /** 사용자 제스처 안에서 동기 호출(await 이전) — AudioContext 생성·resume. */
  ensureAudioContext: () => void;
  /** url 의 오디오를 받아 디코드만 한다(지금 재생은 그대로). 실패하거나 그사이 stopAudio() 가 불리면 null. */
  loadAudio: (url: string) => Promise<AudioBuffer | null>;
  /** 디코드된 버퍼를 즉시 재생한다(이전 소리는 멈춤) — 영상 playing 이벤트에서 부른다(LOG D25 A/V 싱크). */
  playBuffer: (buffer: AudioBuffer) => void;
  /** 소리를 멈추고 진행 중인 디코드도 무효화한다(턴 끝·통화 종료). */
  stopAudio: () => void;
}

export function useWebAudio(): WebAudio {
  const ctxRef = useRef<AudioContext | null>(null);
  const sourceRef = useRef<AudioBufferSourceNode | null>(null);
  const genRef = useRef(0);

  const ensureAudioContext = useCallback(() => {
    if (!ctxRef.current) {
      const Ctor =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (Ctor) ctxRef.current = new Ctor();
    }
    const ctx = ctxRef.current;
    if (ctx && ctx.state === 'suspended') {
      void ctx.resume();
    }
  }, []);

  // 지금 나는 소리만 멈춘다 — 다음 조각 디코드는 살려 둔다(LOG D30).
  const stopSource = useCallback(() => {
    if (sourceRef.current) {
      try {
        sourceRef.current.stop();
      } catch {
        // 이미 끝난 소스
      }
      sourceRef.current = null;
    }
  }, []);

  const stopAudio = useCallback(() => {
    genRef.current += 1; // 진행 중인 디코드도 무효화
    stopSource();
  }, [stopSource]);

  // 응답 음성을 미리 받아 디코드한다 — 영상이 실제로 재생되기 시작한 순간(playing) 바로 소리를 낼 수 있게(LOG D25).
  // 실패하면 null(영상만 재생). 지금 소리는 멈추지 않는다 — 앞 조각이 말하는 동안 다음 조각을 디코드한다(LOG D30).
  // stopAudio 가 그사이 불리면(통화 종료·턴 끝) 결과를 버린다.
  const loadAudio = useCallback(async (url: string): Promise<AudioBuffer | null> => {
    const ctx = ctxRef.current;
    if (!ctx) return null;
    const gen = genRef.current;
    try {
      // 응답이 오지 않으면 영상만이라도 재생되게 15초에서 끊는다(LOG D25 리뷰)
      const signal = typeof AbortSignal.timeout === 'function' ? AbortSignal.timeout(15_000) : undefined;
      const resp = await fetch(url, { signal });
      if (!resp.ok) throw new Error(`audio ${resp.status}`);
      const buffer = await ctx.decodeAudioData(await resp.arrayBuffer());
      return gen === genRef.current ? buffer : null; // 늦게 끝난 디코드가 다음 턴 음성과 겹치지 않게(LOG D24 리뷰)
    } catch (e) {
      console.error('Audio load failed:', e);
      return null;
    }
  }, []);

  const playBuffer = useCallback(
    (buffer: AudioBuffer) => {
      const ctx = ctxRef.current;
      if (!ctx) return;
      stopSource();
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(ctx.destination);
      source.start(0);
      sourceRef.current = source;
    },
    [stopSource],
  );

  useEffect(
    () => () => {
      stopAudio();
      if (ctxRef.current) {
        void ctxRef.current.close().catch(() => {});
        ctxRef.current = null;
      }
    },
    [stopAudio],
  );

  return useMemo(
    () => ({ ensureAudioContext, loadAudio, playBuffer, stopAudio }),
    [ensureAudioContext, loadAudio, playBuffer, stopAudio],
  );
}

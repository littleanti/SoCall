// 응답 음성 재생 — Web Audio (TRD §5.3/§5.4).
//
// 영상은 항상 muted(모바일 자동재생 보장)이고 소리는 여기서 따로 낸다.
// AudioContext 는 반드시 사용자 제스처(전송·음성 모드 진입) 안에서 동기로 만들거나 resume 해야
// iOS 가 막지 않는다 — useEffect 에서 만들지 않는다.

import { useCallback, useEffect, useMemo, useRef } from 'react';

export interface WebAudio {
  /** 사용자 제스처 안에서 동기 호출(await 이전) — AudioContext 생성·resume. */
  ensureAudioContext: () => void;
  /** url 의 오디오를 받아 디코드한 뒤 바로 재생한다(이전 재생은 멈춤). */
  playAudioFromUrl: (url: string) => Promise<void>;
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

  const stopAudio = useCallback(() => {
    genRef.current += 1; // 진행 중인 디코드도 무효화
    if (sourceRef.current) {
      try {
        sourceRef.current.stop();
      } catch {
        // 이미 끝난 소스
      }
      sourceRef.current = null;
    }
  }, []);

  const playAudioFromUrl = useCallback(
    async (url: string) => {
      const ctx = ctxRef.current;
      if (!ctx) return;
      stopAudio();
      const gen = ++genRef.current; // 늦게 끝난 이전 디코드가 새 음성과 겹쳐 재생되지 않게(LOG D24 리뷰)
      try {
        const resp = await fetch(url);
        const audioBuffer = await ctx.decodeAudioData(await resp.arrayBuffer());
        if (gen !== genRef.current) return;
        const source = ctx.createBufferSource();
        source.buffer = audioBuffer;
        source.connect(ctx.destination);
        source.start(0);
        sourceRef.current = source;
      } catch (e) {
        console.error('Audio playback failed:', e);
      }
    },
    [stopAudio],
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
    () => ({ ensureAudioContext, playAudioFromUrl, stopAudio }),
    [ensureAudioContext, playAudioFromUrl, stopAudio],
  );
}

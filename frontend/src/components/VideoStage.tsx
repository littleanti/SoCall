// 통화 영상 무대 — idle 더블 버퍼 + 응답 영상 (TRD §5.4, call.js 이식).
//
// - 비디오 3개(idle-a/idle-b/response)는 명령형 ref 로 다룬다(렌더 비유발). idle 은 blob objectURL 을
//   무작위로 돌려 가며 standby 버퍼에 미리 로드해 두고 ended 에서 스왑한다.
// - 영상은 항상 muted+playsInline(모바일 자동재생 보장) — 소리는 호출부가 Web Audio 로 낸다.
// - 부모는 forwardRef 핸들(loadIdle / playResponse / endResponse)로만 조작한다.

import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef } from 'react';

export interface VideoStageHandle {
  /** idle 영상들을 blob 으로 받아 재생을 시작한다. signal 이 abort 되면 조용히 멈춘다. 실패 시 throw. */
  loadIdle: (urls: string[], signal: AbortSignal) => Promise<void>;
  /** idle 을 숨기고 응답 영상을 띄운다. 재생 가능해지면 영상을 틀고 onReady(소리 시작)를 부른다. */
  playResponse: (videoUrl: string, onReady: () => void) => void;
  /** 응답 영상을 숨기고 idle 로 돌아간다. */
  endResponse: () => void;
}

interface Props {
  /** 응답 준비 중 오버레이(3-dot) */
  loading: boolean;
  onResponseEnded: () => void;
}

const VIDEO_CLASS = 'absolute inset-0 w-full h-full object-cover';

const VideoStage = forwardRef<VideoStageHandle, Props>(function VideoStage({ loading, onResponseEnded }, ref) {
  const idleARef = useRef<HTMLVideoElement>(null);
  const idleBRef = useRef<HTMLVideoElement>(null);
  const responseRef = useRef<HTMLVideoElement>(null);

  const blobsRef = useRef<string[]>([]); // objectURL 배열
  const idleIndexRef = useRef(0);
  const standbyIndexRef = useRef(0); // standby 가 예약한 다음 인덱스
  const activeRef = useRef<HTMLVideoElement | null>(null);
  const standbyRef = useRef<HTMLVideoElement | null>(null);

  const onEndedRef = useRef(onResponseEnded);
  onEndedRef.current = onResponseEnded;

  const pickNextIndex = useCallback(() => {
    const blobs = blobsRef.current;
    if (blobs.length <= 1) return 0;
    let next: number;
    do {
      next = Math.floor(Math.random() * blobs.length);
    } while (next === idleIndexRef.current);
    return next;
  }, []);

  const preloadStandby = useCallback(() => {
    const standby = standbyRef.current;
    const blobs = blobsRef.current;
    if (!standby || blobs.length === 0) return;
    const nextIdx = pickNextIndex();
    standby.src = blobs[nextIdx];
    standby.load();
    standbyIndexRef.current = nextIdx;
  }, [pickNextIndex]);

  const playFirstIdle = useCallback(() => {
    const active = activeRef.current;
    const blobs = blobsRef.current;
    if (!active || blobs.length === 0) return;
    active.src = blobs[idleIndexRef.current];
    active.style.display = 'block';
    void active.play().catch(() => {});
    preloadStandby();
  }, [preloadStandby]);

  const swapToStandby = useCallback(() => {
    const active = activeRef.current;
    const standby = standbyRef.current;
    if (!active || !standby) return;
    idleIndexRef.current = standbyIndexRef.current;
    standby.style.display = 'block';
    void standby.play().catch(() => {});
    active.style.display = 'none';
    activeRef.current = standby;
    standbyRef.current = active;
    preloadStandby();
  }, [preloadStandby]);

  useEffect(() => {
    activeRef.current = idleARef.current;
    standbyRef.current = idleBRef.current;

    // idle ended → 응답 미재생 중일 때만 스왑
    const onIdleEnded = () => {
      const resp = responseRef.current;
      if (!resp || resp.style.display === 'none') swapToStandby();
    };
    const onRespEnded = () => onEndedRef.current();
    const idleA = idleARef.current;
    const idleB = idleBRef.current;
    const resp = responseRef.current;
    idleA?.addEventListener('ended', onIdleEnded);
    idleB?.addEventListener('ended', onIdleEnded);
    resp?.addEventListener('ended', onRespEnded);

    return () => {
      idleA?.removeEventListener('ended', onIdleEnded);
      idleB?.removeEventListener('ended', onIdleEnded);
      resp?.removeEventListener('ended', onRespEnded);
      for (const url of blobsRef.current) URL.revokeObjectURL(url);
      blobsRef.current = [];
    };
  }, [swapToStandby]);

  useImperativeHandle(
    ref,
    () => ({
      loadIdle: async (urls, signal) => {
        for (const url of urls) {
          const blob = await fetch(url, { signal }).then((r) => r.blob());
          if (signal.aborted) return;
          blobsRef.current.push(URL.createObjectURL(blob));
        }
        if (signal.aborted) return;
        playFirstIdle();
      },
      playResponse: (videoUrl, onReady) => {
        if (activeRef.current) activeRef.current.style.display = 'none';
        if (standbyRef.current) standbyRef.current.style.display = 'none';
        const video = responseRef.current;
        if (!video) return;
        video.muted = true; // autoplay 보장
        video.style.display = 'block';
        video.src = videoUrl;
        const start = () => {
          void video.play().catch((e) => console.error('[SoCall] video play failed:', e));
          onReady();
        };
        video.addEventListener('canplay', start, { once: true });
        if (video.readyState >= 3) {
          // 이미 로드 완료(캐시)
          video.removeEventListener('canplay', start);
          start();
        }
      },
      endResponse: () => {
        if (responseRef.current) responseRef.current.style.display = 'none';
        swapToStandby();
      },
    }),
    [playFirstIdle, swapToStandby],
  );

  return (
    <div className="relative flex-1 min-h-0 bg-slate-900 overflow-hidden">
      <video ref={idleARef} muted playsInline autoPlay className={VIDEO_CLASS} />
      <video ref={idleBRef} muted playsInline className={VIDEO_CLASS} style={{ display: 'none' }} />
      <video ref={responseRef} muted playsInline className={VIDEO_CLASS} style={{ display: 'none' }} />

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
  );
});

export default VideoStage;

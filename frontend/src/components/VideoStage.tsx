// 통화 영상 무대 — idle 더블 버퍼 + 응답 영상 (TRD §5.4, call.js 이식).
//
// - 비디오 3개(idle-a/idle-b/response)는 명령형 ref 로 다룬다(렌더 비유발). idle 은 blob objectURL 을
//   무작위로 돌려 가며 standby 버퍼에 미리 로드해 두고 ended 에서 스왑한다.
// - 전환은 opacity 크로스페이드(300ms) — display 토글로 뚝 끊기던 화면을 부드럽게(LOG D24).
// - 영상은 항상 muted+playsInline(모바일 자동재생 보장) — 소리는 호출부가 Web Audio 로 낸다.
// - 응답 영상이 재생 불가(오류)면 onResponseError — 예전엔 ended 가 오지 않아 통화가 멈췄다.
// - 부모는 forwardRef 핸들(loadIdle / playResponse / endResponse)로만 조작한다.
// - D28: 통화 화면 전체를 덮는다(absolute inset-0). 사진 비율이 화면과 많이 달라 cover 로 40% 넘게 잘리면
//   contain 으로 바꿔 얼굴이 잘리지 않게 한다(남는 곳은 검정). 응답 대기 3-dot 은 자막 자리로 옮겼다(얼굴을 덮지 않게).

import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef } from 'react';

export interface VideoStageHandle {
  /** idle 영상들을 blob 으로 받아 재생을 시작한다(이전 idle 은 버림). signal 이 abort 되면 조용히 멈춘다. 실패 시 throw. */
  loadIdle: (urls: string[], signal: AbortSignal) => Promise<void>;
  /** idle 을 숨기고 응답 영상을 띄운다. 재생 가능해지면 영상을 틀고 onReady(소리 시작)를 부른다. */
  /** gate: 이 Promise 가 끝난 뒤에 재생을 시작한다(음성 디코드 대기 — 영상 로딩은 그동안 병렬로). */
  playResponse: (videoUrl: string, onReady: () => void, gate?: Promise<unknown>) => void;
  /** 응답 영상을 숨기고 idle 로 돌아간다. */
  endResponse: () => void;
}

interface Props {
  onResponseEnded: () => void;
  onResponseError: () => void;
}

const VIDEO_CLASS = 'absolute inset-0 w-full h-full object-cover transition-opacity duration-300';
/** cover 로 보이는 비율이 이보다 작으면(= 40% 넘게 잘리면) contain (LOG D28). */
export const MIN_COVER_VISIBLE = 0.6;

/** 화면비·영상비(가로/세로)로 맞춤 방식을 고른다. */
export function chooseFit(containerAspect: number, videoAspect: number): 'cover' | 'contain' {
  if (!(containerAspect > 0) || !(videoAspect > 0)) return 'cover';
  const visible = Math.min(containerAspect / videoAspect, videoAspect / containerAspect);
  return visible < MIN_COVER_VISIBLE ? 'contain' : 'cover';
}

function show(v: HTMLVideoElement | null, on: boolean) {
  if (v) v.style.opacity = on ? '1' : '0';
}

const VideoStage = forwardRef<VideoStageHandle, Props>(function VideoStage({ onResponseEnded, onResponseError }, ref) {
  const rootRef = useRef<HTMLDivElement>(null);
  const idleARef = useRef<HTMLVideoElement>(null);
  const idleBRef = useRef<HTMLVideoElement>(null);
  const responseRef = useRef<HTMLVideoElement>(null);

  const blobsRef = useRef<string[]>([]); // objectURL 배열
  const idleIndexRef = useRef(0);
  const standbyIndexRef = useRef(0); // standby 가 예약한 다음 인덱스
  const activeRef = useRef<HTMLVideoElement | null>(null);
  const standbyRef = useRef<HTMLVideoElement | null>(null);
  const responseActiveRef = useRef(false);
  // 아직 canplay 를 기다리는 응답 시작 콜백 — 턴이 끝나거나 실패하면 떼어 낸다(LOG D24 리뷰).
  const pendingStartRef = useRef<(() => void) | null>(null);
  const pendingPlayingRef = useRef<(() => void) | null>(null);
  const turnTokenRef = useRef(0); // gate 대기 중 턴이 바뀌면 늦게 풀린 gate 가 시작하지 못하게
  const clearPendingStart = useCallback(() => {
    turnTokenRef.current += 1;
    if (pendingStartRef.current) responseRef.current?.removeEventListener('canplay', pendingStartRef.current);
    if (pendingPlayingRef.current) responseRef.current?.removeEventListener('playing', pendingPlayingRef.current);
    pendingStartRef.current = null;
    pendingPlayingRef.current = null;
  }, []);

  const cbRef = useRef({ onResponseEnded, onResponseError });
  cbRef.current = { onResponseEnded, onResponseError };

  const revokeIdle = useCallback(() => {
    for (const url of blobsRef.current) URL.revokeObjectURL(url);
    blobsRef.current = [];
    idleIndexRef.current = 0;
    standbyIndexRef.current = 0;
  }, []);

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
    show(active, true);
    void active.play().catch(() => {});
    preloadStandby();
  }, [preloadStandby]);

  const swapToStandby = useCallback(() => {
    const active = activeRef.current;
    const standby = standbyRef.current;
    if (!active || !standby) return;
    idleIndexRef.current = standbyIndexRef.current;
    void standby.play().catch(() => {});
    show(standby, true);
    show(active, false);
    activeRef.current = standby;
    standbyRef.current = active;
    preloadStandby();
  }, [preloadStandby]);

  useEffect(() => {
    activeRef.current = idleARef.current;
    standbyRef.current = idleBRef.current;

    // idle ended → 응답 미재생 중일 때만 스왑
    const onIdleEnded = () => {
      if (!responseActiveRef.current) swapToStandby();
    };
    const onRespEnded = () => {
      if (responseActiveRef.current) cbRef.current.onResponseEnded();
    };
    const onRespError = () => {
      clearPendingStart();
      if (responseActiveRef.current) cbRef.current.onResponseError();
    };
    const idleA = idleARef.current;
    const idleB = idleBRef.current;
    const resp = responseRef.current;
    idleA?.addEventListener('ended', onIdleEnded);
    idleB?.addEventListener('ended', onIdleEnded);
    resp?.addEventListener('ended', onRespEnded);
    resp?.addEventListener('error', onRespError);

    return () => {
      idleA?.removeEventListener('ended', onIdleEnded);
      idleB?.removeEventListener('ended', onIdleEnded);
      resp?.removeEventListener('ended', onRespEnded);
      resp?.removeEventListener('error', onRespError);
      revokeIdle();
    };
  }, [swapToStandby, revokeIdle, clearPendingStart]);

  // 맞춤 방식 — 영상 크기(loadedmetadata)나 화면 크기(회전·키보드)가 바뀌면 다시 고른다. 영상마다 자기 비율로(리뷰 D28).
  useEffect(() => {
    const root = rootRef.current;
    const videos = [idleARef.current, idleBRef.current, responseRef.current].filter((v): v is HTMLVideoElement => !!v);
    const fitOne = (v: HTMLVideoElement) => {
      if (!root || !(v.videoWidth > 0) || !(v.videoHeight > 0)) return;
      v.style.objectFit = chooseFit(root.clientWidth / Math.max(1, root.clientHeight), v.videoWidth / v.videoHeight);
    };
    const apply = () => videos.forEach(fitOne);
    const onMeta = (e: Event) => fitOne(e.currentTarget as HTMLVideoElement);
    for (const v of videos) v.addEventListener('loadedmetadata', onMeta);
    const ro = typeof ResizeObserver !== 'undefined' && root ? new ResizeObserver(apply) : null;
    if (ro && root) ro.observe(root);
    return () => {
      for (const v of videos) v.removeEventListener('loadedmetadata', onMeta);
      ro?.disconnect();
    };
  }, []);

  useImperativeHandle(
    ref,
    () => ({
      loadIdle: async (urls, signal) => {
        revokeIdle();
        const loaded: string[] = [];
        let ok = false;
        try {
          for (const url of urls) {
            const r = await fetch(url, { signal });
            if (!r.ok) throw new Error(`idle ${r.status}`); // 404 본문을 영상 blob 으로 쓰지 않는다
            const blob = await r.blob();
            if (signal.aborted) return;
            loaded.push(URL.createObjectURL(blob));
          }
          ok = true;
        } finally {
          if (!ok || signal.aborted) loaded.forEach((u) => URL.revokeObjectURL(u)); // 중단·실패한 부분 로드도 회수
        }
        if (signal.aborted) return;
        blobsRef.current = loaded;
        playFirstIdle();
      },
      playResponse: (videoUrl, onReady, gate) => {
        const video = responseRef.current;
        if (!video) return;
        clearPendingStart(); // 이전 턴이 canplay 전에 실패했다면 그 리스너가 남아 있다 — 이중 음성 방지
        responseActiveRef.current = true;
        video.muted = true; // autoplay 보장
        video.src = videoUrl;
        const start = () => {
          pendingStartRef.current = null;
          show(video, true);
          show(activeRef.current, false);
          show(standbyRef.current, false);
          // 소리는 영상 프레임이 실제로 흐르기 시작할 때(playing) 시작한다 — 입 모양과 맞춘다(LOG D25)
          const onPlaying = () => {
            pendingPlayingRef.current = null;
            onReady();
          };
          pendingPlayingRef.current = onPlaying;
          video.addEventListener('playing', onPlaying, { once: true });
          void video.play().catch((e) => {
            // 자동 재생 거부(iOS 저전력 등)는 error 이벤트가 없다 — ended 도 오지 않으므로 직접 복구
            console.error('[SoCall] video play failed:', e);
            if (responseActiveRef.current) cbRef.current.onResponseError();
          });
        };
        const token = turnTokenRef.current;
        const begin = () => {
          pendingStartRef.current = null;
          if (!gate) return start();
          void gate.then(() => {
            if (token === turnTokenRef.current) start();
          });
        };
        if (video.readyState >= 3) {
          begin(); // 이미 로드 완료(캐시)
        } else {
          pendingStartRef.current = begin;
          video.addEventListener('canplay', begin, { once: true });
        }
      },
      endResponse: () => {
        clearPendingStart();
        responseActiveRef.current = false;
        show(responseRef.current, false);
        swapToStandby();
      },
    }),
    [playFirstIdle, swapToStandby, revokeIdle, clearPendingStart],
  );

  return (
    <div ref={rootRef} className="absolute inset-0 bg-black overflow-hidden">
      <video ref={idleARef} muted playsInline autoPlay className={VIDEO_CLASS} style={{ opacity: 1 }} />
      <video ref={idleBRef} muted playsInline className={VIDEO_CLASS} style={{ opacity: 0 }} />
      <video ref={responseRef} muted playsInline className={VIDEO_CLASS} style={{ opacity: 0 }} />
    </div>
  );
});

export default VideoStage;

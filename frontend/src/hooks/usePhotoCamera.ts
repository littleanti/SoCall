// 사진 바로 찍기 — getUserMedia 영상 (LOG D36). 새 연락처(내 자료로 만들기) ② 단계에서 사진 고르기 옆에 쓴다.
//
// - start() 는 클릭 핸들러 안에서 getUserMedia 를 await 없이 바로 부른다 — 브라우저가 사용자 제스처로 본다.
// - 미리보기 <video> 는 화면이 그리고(videoRef) 훅이 스트림을 붙인다. 첫 프레임이 와야 'live' 가 되고 그때부터 찍을 수 있다.
// - capture() 는 프레임 가운데를 aspect(가로/세로)로 잘라 JPEG File 로 넘긴다 — 미리보기 상자를 같은 비율·object-cover 로
//   그리면 보이는 그대로 찍힌다. 앞쪽 카메라는 화면이 미리보기만 좌우로 뒤집어 보이고(mirrored) 사진은 뒤집지 않는다.
// - 카메라는 찍기·그만두기·오류·언마운트·페이지 가려짐 어디서든 반드시 놓는다. 시도마다 번호(sessionRef)를 매겨,
//   getUserMedia 가 늦게 끝나면 지난 시도라면 트랙만 끄고 아무것도 하지 않는다(useVoiceRecorder 와 같은 규칙).

import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';

export type CameraState = 'idle' | 'starting' | 'live';
type Facing = 'environment' | 'user';

const JPEG_QUALITY = 0.92;
// 서버가 긴 변 1024 로 줄이므로(backend/config.py MAX_SOURCE_SIDE) 이보다 큰 프레임은 필요 없다.
// 4:3 으로 청한다 — 16:9 로 받으면 세로 3:4 로 자를 때 화면이 그만큼 더 잘려 나간다(세로로 든 폰은 3:4 로 온다).
const IDEAL_WIDTH = 1440;
const IDEAL_HEIGHT = 1080;

const MSG_DENIED = '카메라를 쓸 수 없어요. 브라우저에서 카메라를 허용한 뒤 다시 눌러 주세요.';
const MSG_NO_DEVICE = '카메라를 찾지 못했어요. 사진을 골라 주세요.';
const MSG_START_FAILED = '카메라를 켜지 못했어요. 사진을 골라 주세요.';
const MSG_BROKEN = '카메라가 꺼졌어요. 다시 찍거나 사진을 골라 주세요.';
const MSG_SHOT_FAILED = '사진을 찍지 못했어요. 다시 찍거나 사진을 골라 주세요.';

/** 이 주소·브라우저에서 바로 찍을 수 있는지 — 보안 출처(https·localhost)가 아니면 getUserMedia 가 없다. */
export function cameraSupported(): boolean {
  return typeof window !== 'undefined' && window.isSecureContext && typeof navigator.mediaDevices?.getUserMedia === 'function';
}

function startErrorMessage(err: unknown): string {
  const name = (err as { name?: string } | null)?.name ?? '';
  if (name === 'NotAllowedError' || name === 'PermissionDeniedError' || name === 'SecurityError') return MSG_DENIED;
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError' || name === 'OverconstrainedError') return MSG_NO_DEVICE;
  return MSG_START_FAILED; // 다른 앱이 카메라를 쓰는 중(NotReadableError) 등
}

interface Options {
  /** 찍는 사진의 가로/세로 비율 — 미리보기 상자와 같게 준다. */
  aspect: number;
  onDone: (file: File) => void;
  onError: (message: string) => void;
}

export interface PhotoCamera {
  state: CameraState;
  /** 미리보기를 좌우로 뒤집어 보일지(앞쪽 카메라·방향을 알 수 없는 웹캠). 찍는 사진은 뒤집지 않는다. */
  mirrored: boolean;
  /** 앞뒤로 바꿀 수 있다(방향을 알려 주는 카메라가 둘 이상) — "카메라 바꾸기"를 보인다. */
  canSwitch: boolean;
  /** 미리보기 <video autoPlay playsInline muted> 에 단다. state 가 idle 이 아닌 동안 그려 둔다. */
  videoRef: RefObject<HTMLVideoElement>;
  /** 클릭 핸들러 안에서 동기로 부른다(await 이전). 이미 켜져 있으면 무시. 마지막에 쓴 카메라로 연다. */
  start: () => void;
  /** 앞쪽 ↔ 뒤쪽. 'live' 가 아니면 무시(켜는 중에 또 열지 않는다). */
  switchCamera: () => void;
  /** 지금 보이는 프레임을 찍어 onDone 으로 넘기고 카메라를 놓는다. 'live' 가 아니면 무시. */
  capture: () => void;
  /** 카메라를 놓는다(알림 없음). */
  cancel: () => void;
}

export function usePhotoCamera(options: Options): PhotoCamera {
  const optsRef = useRef(options);
  optsRef.current = options;

  const [state, setState] = useState<CameraState>('idle');
  const [stream, setStream] = useState<MediaStream | null>(null); // 미리보기에 붙일 스트림(붙이기는 아래 effect)
  const [mirrored, setMirrored] = useState(false);
  const [canSwitch, setCanSwitch] = useState(false);

  const videoRef = useRef<HTMLVideoElement>(null);
  const stateRef = useRef<CameraState>('idle'); // 핸들러가 즉시 읽는 상태 미러
  const sessionRef = useRef(0); // 시도 번호 — 올라가면 지난 시도의 늦은 결과는 버린다
  const streamRef = useRef<MediaStream | null>(null);
  const facingRef = useRef<Facing>('environment'); // 그분을 찍거나 인화된 사진을 찍는 일이 많아 뒤쪽이 기본

  const setCamState = useCallback((next: CameraState) => {
    stateRef.current = next;
    setState(next);
  }, []);

  // 카메라를 놓는다. 트랙 핸들러를 먼저 떼므로 onended 알림은 나오지 않는다.
  const release = useCallback(() => {
    const current = streamRef.current;
    streamRef.current = null;
    current?.getTracks().forEach((t) => {
      t.onended = null;
      t.stop();
    });
  }, []);

  const cancel = useCallback(() => {
    sessionRef.current += 1; // 아직 끝나지 않은 getUserMedia·toBlob 은 결과가 와도 버린다
    release();
    if (stateRef.current !== 'idle') {
      setCamState('idle');
      setStream(null);
    }
  }, [release, setCamState]);

  const fail = useCallback(
    (message: string) => {
      cancel();
      optsRef.current.onError(message);
    },
    [cancel],
  );

  const open = useCallback(
    (facing: Facing) => {
      const session = ++sessionRef.current;
      release(); // 카메라 바꾸기 — 앞의 것을 먼저 놓는다(휴대폰은 카메라 둘을 함께 열지 못한다)
      setCamState('starting');
      setStream(null);

      let pending: Promise<MediaStream>;
      try {
        // await 없이 바로 — 사용자 제스처 안에서 불러야 권한 팝업이 뜬다. ideal 이라 맞는 카메라가 없어도 실패하지 않는다.
        pending = navigator.mediaDevices.getUserMedia({
          audio: false,
          video: { facingMode: { ideal: facing }, width: { ideal: IDEAL_WIDTH }, height: { ideal: IDEAL_HEIGHT } },
        });
      } catch (err) {
        fail(startErrorMessage(err)); // 일부 브라우저는 동기로 던진다
        return;
      }

      pending.then(
        (next) => {
          if (session !== sessionRef.current) {
            next.getTracks().forEach((t) => t.stop()); // 기다리는 사이 취소·언마운트됨 — 카메라만 바로 놓는다
            return;
          }
          if (document.hidden) {
            // 기다리는 사이 화면이 가려졌다 — 보이지 않는 곳에서 켜지 않는다(이 뒤로는 visibilitychange 가 다시 오지 않는다)
            next.getTracks().forEach((t) => t.stop());
            cancel();
            return;
          }
          streamRef.current = next;
          facingRef.current = facing; // 열린 뒤에 기억한다 — 실패한 쪽을 다음에 또 열지 않게
          const track = next.getVideoTracks()[0];
          if (!track) {
            fail(MSG_START_FAILED);
            return;
          }
          // 카메라가 빠지거나 다른 앱이 가져가면 여기로 온다(우리가 stop() 한 것은 오지 않는다).
          track.onended = () => {
            if (session === sessionRef.current) fail(MSG_BROKEN);
          };
          // 휴대폰은 방향을 알려 준다. 알려 주지 않으면 PC 웹캠으로 보고 거울처럼 보인다.
          const actual = track.getSettings().facingMode;
          setMirrored(actual ? actual === 'user' : true);
          setStream(next);
          // 권한을 받은 뒤라야 카메라 목록이 다 보인다.
          navigator.mediaDevices.enumerateDevices().then(
            (devices) => {
              // 방향을 알려 주는 카메라(휴대폰)일 때만 — 방향 없는 PC 웹캠은 facingMode 로는 다른 카메라가 열리지 않는다
              if (session === sessionRef.current) setCanSwitch(Boolean(actual) && devices.filter((d) => d.kind === 'videoinput').length > 1);
            },
            () => {},
          );
        },
        (err) => {
          if (session === sessionRef.current) fail(startErrorMessage(err));
        },
      );
    },
    [cancel, fail, release, setCamState],
  );

  const start = useCallback(() => {
    if (stateRef.current !== 'idle') return;
    if (!cameraSupported()) {
      optsRef.current.onError(MSG_START_FAILED);
      return;
    }
    open(facingRef.current);
  }, [open]);

  const switchCamera = useCallback(() => {
    if (stateRef.current !== 'live') return; // 켜는 중에 또 열면 휴대폰은 두 카메라를 함께 열지 못해 실패한다
    open(facingRef.current === 'environment' ? 'user' : 'environment');
  }, [open]);

  const capture = useCallback(() => {
    const video = videoRef.current;
    if (stateRef.current !== 'live' || !video || !video.videoWidth || !video.videoHeight) return;
    if (video.paused) {
      // 자동 재생이 막혀 미리보기가 멈춰 있다(절전 모드 등) — 멈춘 장면을 찍지 않고 이번 누름으로 재생부터 한다
      video.play().catch(() => {});
      return;
    }
    const vw = video.videoWidth;
    const vh = video.videoHeight;
    // object-cover 와 같은 가운데 자르기 — 화면에 보이는 영역만 남긴다.
    let cw = vw;
    let ch = vh;
    if (vw / vh > optsRef.current.aspect) cw = Math.round(vh * optsRef.current.aspect);
    else ch = Math.round(vw / optsRef.current.aspect);
    const canvas = document.createElement('canvas');
    canvas.width = cw;
    canvas.height = ch;
    const session = sessionRef.current;
    try {
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('no 2d context');
      ctx.drawImage(video, Math.round((vw - cw) / 2), Math.round((vh - ch) / 2), cw, ch, 0, 0, cw, ch);
      canvas.toBlob(
        (blob) => {
          if (session !== sessionRef.current) return; // 기다리는 사이 그만둠·두 번 누름
          if (!blob || blob.size === 0) {
            fail(MSG_SHOT_FAILED);
            return;
          }
          cancel(); // 카메라를 놓고 닫는다
          optsRef.current.onDone(new File([blob], 'camera.jpg', { type: 'image/jpeg' }));
        },
        'image/jpeg',
        JPEG_QUALITY,
      );
    } catch {
      fail(MSG_SHOT_FAILED);
    }
  }, [cancel, fail]);

  // 스트림을 미리보기에 붙이고 첫 프레임을 기다린다. <video> 는 state 가 idle 이 아닌 동안 화면이 그려 둔다.
  useEffect(() => {
    const video = videoRef.current;
    if (!stream || !video) return;
    const onFrame = () => {
      if (streamRef.current === stream && stateRef.current === 'starting' && video.readyState >= 2 && video.videoWidth > 0) {
        setCamState('live');
      }
    };
    video.addEventListener('loadeddata', onFrame);
    video.addEventListener('playing', onFrame);
    video.addEventListener('resize', onFrame); // 일부 브라우저는 loadeddata 때 아직 크기가 0 이다
    video.srcObject = stream;
    video.play().catch(() => {}); // autoPlay·muted 가 이미 재생한다 — 여기서 막혀도 그대로 둔다
    return () => {
      video.removeEventListener('loadeddata', onFrame);
      video.removeEventListener('playing', onFrame);
      video.removeEventListener('resize', onFrame);
      video.srcObject = null;
    };
  }, [stream, setCamState]);

  // 화면이 가려지면(다른 앱·탭) 카메라를 끈다 — 보이지 않는 곳에서 켜 두지 않는다. 다시 누르면 켜진다.
  // 권한을 기다리는 동안(스트림 없음)은 그대로 둔다 — 권한 창이 화면을 가린 것일 수 있다.
  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden && streamRef.current) cancel();
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, [cancel]);

  // 페이지를 떠나면 카메라를 놓는다. 상태는 건드리지 않는다(언마운트 중).
  useEffect(
    () => () => {
      sessionRef.current += 1;
      release();
      stateRef.current = 'idle';
    },
    [release],
  );

  return { state, mirrored, canSwitch, videoRef, start, switchCamera, capture, cancel };
}

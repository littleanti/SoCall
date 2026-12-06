// 새 연락처 — 내 자료로 만들기(LOG D34). 4단계: ① 이름 → ② 사진 → ③ 목소리 → ④ 대화 내역 또는 말투 → "저장하고 전화 걸기".
// (WIREFRAMES §4.3, LOG D26 의 마법사를 옮겼다. 한 화면에 할 일 하나 — P2.)
// LOG D33: ③ 파일 고르기 옆에 브라우저에서 바로 녹음(useVoiceRecorder, https·localhost 에서만).
// LOG D34: 기본 사진은 "기본으로 바로 만들기" 쪽으로 옮겼다. ④ 에서 고른 말투(speech_style)는 대화를 넣지 않았을 때 쓴다.
// LOG D36: ② 사진 고르기 옆에 바로 찍기(usePhotoCamera). ④ 는 "있어요/없어요" 대답에 따라 대화 넣기와 말투 고르기 중
//          한쪽만 보인다 — 있어요(기본)면 넣은 대화의 말투를 따르고, 없어요면 고른 말투로 이야기한다.

import { useEffect, useRef, useState } from 'react';
import { parseKakaoChatTail, MAX_CHAT_CHARS } from '@/lib/chatFile';
import { DEFAULT_TONE, type ToneId } from '@/lib/defaults';
import { cameraSupported, usePhotoCamera } from '@/hooks/usePhotoCamera';
import { recorderSupported, useVoiceRecorder } from '@/hooks/useVoiceRecorder';
import { useToast } from '@/components/Toast';
import PageHeader from '@/components/PageHeader';
import { CameraIcon, CheckIcon, MicIcon } from '@/components/icons';
import TonePicker from './TonePicker';
import { MAX_NAME, StepProgress, WizardNav, inputClass, nameError, onRadioKeyDown, useSubmitContact } from './shared';

// 서버 한도(backend/config.py MAX_PHOTO_BYTES·MAX_AUDIO_BYTES)와 같게 — 올리기 전에 미리 알린다.
const MAX_PHOTO_MB = 15;
const MAX_AUDIO_MB = 30;
const tooBig = (file: File, mb: number) => file.size > mb * 1024 * 1024;

// 바로 녹음 길이 — 5초보다 짧으면 다시 녹음, 60초에서 저절로 끝난다(LOG D33).
const MIN_REC_SEC = 5;
const MAX_REC_SEC = 60;
const READ_ALOUD =
  '안녕하세요. 오늘 하루는 어떻게 보내셨어요? 저는 잘 지내고 있어요. 밥은 잘 챙겨 드시고, 날씨가 추우니까 따뜻하게 입고 다니세요. 보고 싶어요. 또 전화할게요.';
const recClock = (sec: number) => `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;

// 바로 찍는 사진의 가로/세로 — 미리보기 상자(aspect-[3/4])와 같아야 보이는 그대로 찍힌다(LOG D36).
const CAMERA_ASPECT = 3 / 4;

// ④ "나눈 대화가 있나요?"의 대답 — 고른 쪽만 보인다(LOG D36).
const CHAT_ANSWERS = [
  { hasChat: true, label: '있어요' },
  { hasChat: false, label: '없어요' },
] as const;
const MSG_NEED_CHAT = '대화를 넣어 주세요. 대화가 없으면 ‘없어요’를 눌러 주세요.';
const MSG_CHAT_UNUSED = '적어 둔 대화는 쓰지 않아요. 대화의 말투로 이야기하려면 ‘있어요’를 눌러 주세요.';

const STEPS = [
  { title: '누구와 이야기할까요?' },
  { title: '그분의 사진을 골라 주세요' },
  { title: '그분의 목소리를 들려주세요' },
  { title: '나눈 대화가 있나요?' },
];

function Tips({ items }: { items: string[] }) {
  return (
    <ul className="space-y-2">
      {items.map((t) => (
        <li key={t} className="flex items-start gap-2 text-lg text-slate-700">
          <CheckIcon className="w-6 h-6 flex-shrink-0 text-emerald-600 mt-0.5" />
          {t}
        </li>
      ))}
    </ul>
  );
}

export default function OwnDataWizard({ active, onExit }: { active: boolean; onExit: () => void }) {
  const { pushToast } = useToast();
  const headingRef = useRef<HTMLHeadingElement>(null);
  // 고르기 화면에서 들어오면 단계 제목으로 포커스 — 누른 카드가 사라져 body 로 떨어지지 않게(단계 이동 때는 그대로)
  useEffect(() => {
    if (active) headingRef.current?.focus();
  }, [active]);

  const [step, setStep] = useState(0);
  const [name, setName] = useState('');
  const [myName, setMyName] = useState('');
  const [photo, setPhoto] = useState<File | null>(null);
  const [photoPreview, setPhotoPreview] = useState('');
  const [photoShot, setPhotoShot] = useState(false); // 바로 찍은 사진이면 true, 고른 파일이면 false
  const [canShoot] = useState(cameraSupported);
  const shootBtnRef = useRef<HTMLButtonElement>(null); // 지금 사진 찍기 / 다시 찍기
  const camPanelRef = useRef<HTMLDivElement>(null); // 카메라 패널 — 켜지면 화면 위쪽으로 올린다
  const camPanelBtnRef = useRef<HTMLButtonElement>(null); // 찍기
  const [shotNotice, setShotNotice] = useState(''); // 사진을 찍었을 때 한 번 알리는 문구(화면 읽기용)
  const [audio, setAudio] = useState<File | null>(null);
  const [audioPreview, setAudioPreview] = useState('');
  const audioPreviewRef = useRef('');
  const [recordedSec, setRecordedSec] = useState<number | null>(null); // 바로 녹음한 목소리면 길이(초), 고른 파일이면 null
  const [canRecord] = useState(recorderSupported);
  const photoReqRef = useRef(0); // 사진 고르기 번호 — 늦게 끝난 미리보기가 나중 선택을 덮지 않게
  const recordBtnRef = useRef<HTMLButtonElement>(null); // 지금 녹음하기 / 다시 녹음하기
  const recPanelBtnRef = useRef<HTMLButtonElement>(null); // 그만두기(마이크 켜는 중) / 녹음 끝내기(녹음 중) — 같은 버튼
  const [recDoneNotice, setRecDoneNotice] = useState(''); // 녹음이 끝났을 때 한 번 알리는 문구(화면 읽기용)
  const [chatHistory, setChatHistory] = useState('');
  const [chatFileName, setChatFileName] = useState('');
  const [hasChat, setHasChat] = useState(true); // ④ 대답 — 있어요(기본, 대화 넣기만 보임) / 없어요(말투 고르기만 보임)
  const [tone, setTone] = useState<ToneId>(DEFAULT_TONE); // 대화를 넣지 않았을 때의 말투(LOG D34)
  const [error, setError] = useState('');
  const [blockedCount, setBlockedCount] = useState(0); // 다음·저장이 막힌 횟수 — 같은 문구로 또 막혀도 문구를 다시 보이게
  const errorRef = useRef<HTMLDivElement>(null);
  const photoInputRef = useRef<HTMLInputElement>(null);
  const audioInputRef = useRef<HTMLInputElement>(null);
  const chatInputRef = useRef<HTMLInputElement>(null);

  useEffect(
    () => () => {
      if (audioPreviewRef.current) URL.revokeObjectURL(audioPreviewRef.current);
    },
    [],
  );

  const recorder = useVoiceRecorder({
    minSeconds: MIN_REC_SEC,
    maxSeconds: MAX_REC_SEC,
    onDone: (file, sec) => {
      if (tooBig(file, MAX_AUDIO_MB)) {
        setError(`녹음이 너무 커요. 다시 녹음하거나 ${MAX_AUDIO_MB}MB 이하 파일을 골라 주세요.`);
        return;
      }
      setError('');
      setAudioFile(file, sec);
      setRecDoneNotice(`녹음했어요 · ${sec}초`);
    },
    onError: setError,
  });
  const recording = recorder.state !== 'idle';

  // 녹음 패널이 뜨고 닫힐 때 포커스를 옮긴다 — 누른 버튼이 사라져 포커스가 body 로 떨어지지 않게(화면 읽기·키보드).
  // 상태가 실제로 바뀔 때만 움직인다(단계 첫 렌더에선 그대로). 단계를 떠나며 취소되면 녹음 버튼이 없어 아무 일도 없다.
  const prevRecStateRef = useRef(recorder.state);
  useEffect(() => {
    if (prevRecStateRef.current === recorder.state) return;
    prevRecStateRef.current = recorder.state;
    if (recorder.state === 'idle') recordBtnRef.current?.focus();
    else recPanelBtnRef.current?.focus();
  }, [recorder.state]);

  const camera = usePhotoCamera({
    aspect: CAMERA_ASPECT,
    onDone: (file) => {
      setError('');
      setPhotoShot(true);
      showPhoto(file, ++photoReqRef.current);
      setShotNotice('사진을 찍었어요');
    },
    onError: setError,
  });
  const shooting = camera.state !== 'idle';
  const busy = recording || shooting; // 마이크·카메라가 켜진 동안은 단계를 옮기지 못한다

  // 카메라 패널이 뜨고 닫힐 때 포커스를 옮긴다(녹음과 같은 이유). 켜질 때는 패널을 화면 위쪽으로 올린다 —
  // 미리보기가 길어 패널이 한 화면에 들어오게. 켜는 중 → 켜짐, 카메라 바꾸기는 포커스를 그대로 둔다.
  const prevCamStateRef = useRef(camera.state);
  useEffect(() => {
    const prev = prevCamStateRef.current;
    if (prev === camera.state) return;
    prevCamStateRef.current = camera.state;
    if (camera.state === 'idle') shootBtnRef.current?.focus();
    else if (prev === 'idle') {
      camPanelBtnRef.current?.focus({ preventScroll: true });
      camPanelRef.current?.scrollIntoView({ block: 'start' });
    }
  }, [camera.state]);

  // 오류 문구가 화면 밖(상단 머리말·하단 고정 버튼 뒤 포함)에 있으면 보이는 곳으로 옮긴다 —
  // 문구가 새로 생겼을 때와, 화면을 내려 둔 채 다음·저장을 눌러 같은 문구로 또 막혔을 때.
  useEffect(() => {
    if (error) errorRef.current?.scrollIntoView({ block: 'nearest' });
  }, [error, blockedCount]);

  /** 다음·저장을 막고 이유를 보인다. */
  const block = (msg: string) => {
    setError(msg);
    setBlockedCount((n) => n + 1);
  };

  const goTo = (next: number) => {
    recorder.cancel(); // 단계를 옮기면 녹음 중이던 것은 버린다(마이크도 놓는다)
    camera.cancel(); // 카메라도 놓는다
    setRecDoneNotice('');
    setShotNotice('');
    setError('');
    setStep(next);
    window.scrollTo({ top: 0 });
  };
  const { submitting, submit } = useSubmitContact({ name: 0, photo: 1, voice: 2 }, goTo, setError);

  const showPhoto = (file: File, req: number) => {
    setPhoto(file);
    const reader = new FileReader();
    reader.onload = (ev) => {
      if (req === photoReqRef.current) setPhotoPreview((ev.target?.result as string) ?? '');
    };
    reader.readAsDataURL(file);
  };

  const onPhoto = (file: File | null) => {
    if (photoInputRef.current) photoInputRef.current.value = '';
    if (!file) return;
    setError('');
    if (tooBig(file, MAX_PHOTO_MB)) {
      setError(`사진이 너무 커요. ${MAX_PHOTO_MB}MB 이하로 골라 주세요.`);
      return;
    }
    setPhotoShot(false);
    setShotNotice('');
    showPhoto(file, ++photoReqRef.current);
  };

  const onShoot = () => {
    setError('');
    setShotNotice('');
    camera.start(); // 클릭 안에서 바로 — getUserMedia 가 사용자 제스처로 인정되게
  };

  // 고른 파일·바로 녹음 공통 — 미리보기 URL 은 바꿀 때마다 앞의 것을 놓는다.
  const setAudioFile = (file: File, sec: number | null) => {
    if (audioPreviewRef.current) URL.revokeObjectURL(audioPreviewRef.current);
    const url = URL.createObjectURL(file);
    audioPreviewRef.current = url;
    setAudio(file);
    setAudioPreview(url);
    setRecordedSec(sec);
  };

  const onAudio = (file: File | null) => {
    if (audioInputRef.current) audioInputRef.current.value = '';
    if (!file) return;
    setError('');
    if (tooBig(file, MAX_AUDIO_MB)) {
      setError(`목소리 파일이 너무 커요. ${MAX_AUDIO_MB}MB 이하로 골라 주세요.`);
      return;
    }
    setAudioFile(file, null);
  };

  const onRecord = () => {
    setError('');
    setRecDoneNotice('');
    recorder.start(); // 클릭 안에서 바로 — getUserMedia 가 사용자 제스처로 인정되게
  };

  const onChatFile = (file: File | null) => {
    if (chatInputRef.current) chatInputRef.current.value = '';
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      setChatHistory(parseKakaoChatTail((ev.target?.result as string) ?? '', MAX_CHAT_CHARS));
      setChatFileName(file.name);
    };
    reader.onerror = () => pushToast('대화 파일을 읽지 못했어요. 다른 파일을 골라 주세요.', 'error');
    reader.readAsText(file, 'utf-8');
  };

  const onAnswer = (next: boolean) => {
    setHasChat(next);
    setError('');
  };

  /** 서버에 보낼 대화 — 붙여넣은 머리말 정리·말미 컷. "없어요"면 적어 둔 것이 있어도 보내지 않는다. */
  const chatToSend = () => (hasChat ? parseKakaoChatTail(chatHistory, MAX_CHAT_CHARS).trim() : '');

  /** 이 단계를 넘어가도 되는지 — 안 되면 문구. */
  const stepError = (i: number): string => {
    if (i === 0) return nameError(name, myName);
    if (i === 1 && !photo) return '사진을 찍거나 골라 주세요.';
    if (i === 2 && !audio) return '목소리를 녹음하거나 녹음 파일을 골라 주세요.';
    if (i === 3 && hasChat && !chatToSend()) return MSG_NEED_CHAT; // 대화도 말투도 고르지 않은 채 저장되지 않게
    return '';
  };

  const onNext = () => {
    const msg = stepError(step);
    if (msg) {
      block(msg);
      return;
    }
    goTo(step + 1);
  };

  const onBack = () => (step === 0 ? onExit() : goTo(step - 1)); // 첫 단계에서 뒤로 = 고르기 화면(적은 것은 남는다)

  const onSubmit = () => {
    for (let i = 0; i < STEPS.length; i++) {
      const msg = stepError(i);
      if (msg) {
        if (i !== step) goTo(i);
        block(msg);
        return;
      }
    }
    void submit(async () => {
      const fd = new FormData();
      fd.append('photo', photo as File);
      fd.append('audio', audio as File);
      fd.append('name', name.trim());
      if (myName.trim()) fd.append('my_name', myName.trim());
      const chat = chatToSend();
      if (chat) fd.append('chat_history', chat);
      fd.append('speech_style', tone); // 대화를 넣었으면 분석이 실패했을 때만 쓰인다
      return fd;
    });
  };

  const last = step === STEPS.length - 1;

  // ④ 단계는 화면이 길고 오류가 대답 칸에 관한 것이라 대답 칸 바로 위에 보인다 — 아래쪽에 두면 문구를 보려고
  // 내려갔을 때 눌러야 할 "없어요"가 화면 밖으로 밀린다. 다른 단계는 입력 아래에 보인다.
  const errorBox = error && (
    <div key={blockedCount} ref={errorRef} role="alert" className="scroll-mt-20 scroll-mb-28 rounded-2xl px-4 py-3 bg-red-50 border border-red-200 text-lg text-red-700">
      {error}
    </div>
  );

  return (
    <>
      <PageHeader title="새 연락처" onBack={onBack} backDisabled={submitting || busy} />
      <section className="max-w-lg mx-auto px-4 pt-5 pb-36 space-y-6">
        <StepProgress step={step} total={STEPS.length} />

        <h2 id="own-step-title" ref={headingRef} tabIndex={-1} className="text-2xl font-bold text-slate-900 focus:outline-none">
          {STEPS[step].title}
        </h2>

        {step === 0 && (
          <div className="space-y-5">
            <label className="block space-y-2">
              <span className="text-lg font-semibold text-slate-800">
                상대방 이름 <span className="text-red-600">*</span>
              </span>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="예: 손주, 엄마" maxLength={MAX_NAME} className={inputClass} autoFocus />
            </label>
            <label className="block space-y-2">
              <span className="text-lg font-semibold text-slate-800">대화 속 나의 이름 (선택)</span>
              <input value={myName} onChange={(e) => setMyName(e.target.value)} placeholder="예: 할머니" maxLength={MAX_NAME} className={inputClass} />
              <span className="block text-base text-slate-600 leading-relaxed">
                카톡 대화에 나오는 내 이름을 적으면 말투를 더 잘 익히고, 그 이름으로 불러 드려요.
              </span>
            </label>
          </div>
        )}

        {step === 1 && (
          <div className="space-y-5">
            {shooting ? (
              <div ref={camPanelRef} className="scroll-mt-16 rounded-3xl border-2 border-indigo-200 bg-indigo-50 p-4 space-y-4">
                <p className="text-xl font-bold text-indigo-900">{camera.state === 'live' ? '얼굴을 하얀 선에 맞춰 주세요' : '카메라를 켜고 있어요'}</p>
                {/* 상자 비율은 CAMERA_ASPECT 와 같게 — object-cover 로 보이는 영역이 그대로 찍힌다.
                    너비로 크기를 정한다(높이 45dvh·24rem 까지) — 좁은 화면에서도 비율이 깨지지 않게 */}
                <div className="relative mx-auto w-[min(100%,33.75dvh,18rem)] aspect-[3/4] rounded-2xl overflow-hidden bg-slate-900">
                  <video
                    ref={camera.videoRef}
                    autoPlay
                    playsInline
                    muted
                    aria-label="카메라 미리보기"
                    className={`w-full h-full object-cover ${camera.mirrored ? '-scale-x-100' : ''}`}
                  />
                  {camera.state === 'live' ? (
                    <div className="absolute inset-0 flex items-center justify-center pointer-events-none" aria-hidden>
                      <div className="w-[62%] h-[68%] rounded-[50%] border-4 border-white/80" />
                    </div>
                  ) : (
                    <p className="absolute inset-0 flex items-center justify-center px-4 text-center text-lg text-white leading-relaxed">
                      카메라를 써도 되는지 물으면 허용을 눌러 주세요.
                    </p>
                  )}
                </div>
                {/* 켜지기 전에도 포커스를 받을 수 있게 disabled 대신 aria-disabled — 켜지면 같은 버튼으로 찍는다 */}
                <button
                  ref={camPanelBtnRef}
                  type="button"
                  onClick={camera.capture}
                  aria-disabled={camera.state !== 'live'}
                  className={`w-full min-h-16 flex items-center justify-center gap-3 rounded-2xl bg-socall-gradient text-white text-xl font-semibold shadow-glow transition-transform ${
                    camera.state === 'live' ? 'active:scale-[.98]' : 'opacity-60'
                  }`}
                >
                  <CameraIcon className="w-7 h-7" />
                  찍기
                </button>
                <div className="flex gap-3">
                  {camera.canSwitch && (
                    <button
                      type="button"
                      onClick={camera.switchCamera}
                      aria-disabled={camera.state !== 'live'}
                      className={`flex-1 min-h-12 rounded-2xl border-2 border-slate-300 bg-white text-lg font-semibold text-slate-700 ${
                        camera.state === 'live' ? '' : 'opacity-60'
                      }`}
                    >
                      카메라 바꾸기
                    </button>
                  )}
                  <button type="button" onClick={camera.cancel} className="flex-1 min-h-12 rounded-2xl border-2 border-slate-300 bg-white text-lg font-semibold text-slate-700">
                    그만두기
                  </button>
                </div>
              </div>
            ) : (
              <>
                {photoPreview && (
                  <div className="rounded-3xl border-2 border-slate-200 bg-white overflow-hidden">
                    <img src={photoPreview} alt={photoShot ? '방금 찍은 사진' : '고른 사진'} className="max-h-72 w-full object-contain" />
                  </div>
                )}
                {canShoot ? (
                  <button
                    ref={shootBtnRef}
                    type="button"
                    onClick={onShoot}
                    className="w-full min-h-16 flex items-center justify-center gap-3 rounded-3xl bg-socall-gradient text-white text-xl font-semibold shadow-glow active:scale-[.98] transition-transform"
                  >
                    <CameraIcon className="w-7 h-7" />
                    {photoShot ? '다시 찍기' : '지금 사진 찍기'}
                  </button>
                ) : (
                  <p className="rounded-2xl px-4 py-3 bg-slate-100 text-base text-slate-700 leading-relaxed">
                    이 주소에서는 바로 사진을 찍을 수 없어요. 사진을 골라 주세요.
                  </p>
                )}
                <label className="flex items-center justify-center gap-3 min-h-24 rounded-3xl border-2 border-dashed border-slate-300 bg-white text-slate-600 text-lg font-semibold cursor-pointer hover:border-indigo-400 px-4">
                  <input ref={photoInputRef} type="file" accept="image/jpeg,image/png" hidden onChange={(e) => onPhoto(e.target.files?.[0] ?? null)} />
                  <span className="text-3xl" aria-hidden>
                    🖼️
                  </span>
                  <span className="truncate">{photo && !photoShot ? '다른 사진 고르기' : '사진 고르기 (JPG · PNG)'}</span>
                </label>
              </>
            )}
            <Tips items={['정면을 바라보는 얼굴이 크게 나온 사진', '밝은 곳에서 찍은 사진', '여러 사람이 함께 나온 사진은 피해 주세요']} />
            {/* 화면 읽기 프로그램용 — 상태가 바뀔 때만 알린다 */}
            <p className="sr-only" aria-live="polite">
              {camera.state === 'live' ? '카메라가 켜졌어요' : camera.state === 'starting' ? '카메라를 켜고 있어요' : shotNotice}
            </p>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-5">
            {recording ? (
              <div className="rounded-3xl border-2 border-red-200 bg-red-50 p-5 space-y-4">
                <p className="flex items-center gap-3 text-xl font-bold text-red-700">
                  <span className="w-4 h-4 flex-shrink-0 rounded-full bg-red-600 motion-safe:animate-pulse" aria-hidden />
                  {recorder.state === 'recording' ? (
                    <span>
                      녹음하고 있어요 · <span className="tabular-nums">{recClock(recorder.seconds)}</span>
                    </span>
                  ) : (
                    <span>마이크를 켜고 있어요. 마이크 허용을 눌러 주세요.</span>
                  )}
                </p>
                <div className="space-y-2">
                  <p className="text-base font-semibold text-slate-700">그분이 아래 글을 소리 내어 읽어 주세요</p>
                  <p className="rounded-2xl bg-white border border-red-100 px-4 py-3 text-xl leading-relaxed text-slate-900">{READ_ALOUD}</p>
                </div>
                {/* 한 버튼이 그만두기 → 녹음 끝내기로 바뀐다 — 마이크가 켜져도 포커스가 그대로 남는다 */}
                <button
                  ref={recPanelBtnRef}
                  type="button"
                  onClick={recorder.state === 'recording' ? recorder.stop : recorder.cancel}
                  className={`w-full min-h-14 rounded-2xl text-lg font-semibold active:scale-[.98] transition-transform ${
                    recorder.state === 'recording' ? 'bg-red-600 text-white' : 'border-2 border-slate-300 bg-white text-slate-700'
                  }`}
                >
                  {recorder.state === 'recording' ? '녹음 끝내기' : '그만두기'}
                </button>
                <p className="text-base text-slate-600">{`10초쯤 녹음하면 좋아요. ${MAX_REC_SEC}초가 되면 저절로 끝나요.`}</p>
              </div>
            ) : (
              <>
                {canRecord ? (
                  <button
                    ref={recordBtnRef}
                    type="button"
                    onClick={onRecord}
                    className="w-full min-h-16 flex items-center justify-center gap-3 rounded-3xl bg-socall-gradient text-white text-xl font-semibold shadow-glow active:scale-[.98] transition-transform"
                  >
                    <MicIcon className="w-7 h-7" />
                    {recordedSec !== null ? '다시 녹음하기' : '지금 녹음하기'}
                  </button>
                ) : (
                  <p className="rounded-2xl px-4 py-3 bg-slate-100 text-base text-slate-700 leading-relaxed">
                    이 주소에서는 바로 녹음을 쓸 수 없어요. 녹음 파일을 골라 주세요.
                  </p>
                )}
                <label className="flex items-center justify-center gap-3 min-h-24 rounded-3xl border-2 border-dashed border-slate-300 bg-white text-slate-600 text-lg font-semibold cursor-pointer hover:border-indigo-400 px-4">
                  <input ref={audioInputRef} type="file" accept="audio/*" hidden onChange={(e) => onAudio(e.target.files?.[0] ?? null)} />
                  <span className="text-3xl" aria-hidden>
                    🎙️
                  </span>
                  <span className="truncate">{audio && recordedSec === null ? '다른 녹음 고르기' : '녹음 파일 고르기'}</span>
                </label>
                {audio && audioPreview && (
                  <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3">
                    <p className="text-lg text-slate-800 truncate">
                      {recordedSec !== null ? (
                        `방금 녹음한 목소리 · ${recordedSec}초`
                      ) : (
                        <>
                          <span aria-hidden>📎</span> {audio.name}
                        </>
                      )}
                    </p>
                    <audio controls src={audioPreview} className="w-full" />
                  </div>
                )}
              </>
            )}
            <Tips items={['조용한 곳에서 녹음한 목소리', '그분 혼자 말씀하시는 목소리', '10초 이상 (파일은 wav · mp3 · m4a 등)']} />
            {/* 화면 읽기 프로그램용 — 상태가 바뀔 때만 알린다(초마다 읽지 않게 시간은 넣지 않는다) */}
            <p className="sr-only" aria-live="polite">
              {recorder.state === 'recording' ? '녹음하고 있어요' : recorder.state === 'starting' ? '마이크를 켜고 있어요' : recDoneNotice}
            </p>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4">
            {errorBox}
            {/* 제목의 물음에 답한다 — 고른 쪽만 아래에 보인다(대화 넣기 / 말투 고르기) */}
            <div role="radiogroup" aria-labelledby="own-step-title" className="grid grid-cols-2 gap-3">
              {CHAT_ANSWERS.map((a, i) => {
                const selected = hasChat === a.hasChat;
                return (
                  <button
                    key={a.label}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    tabIndex={selected ? 0 : -1}
                    onClick={() => onAnswer(a.hasChat)}
                    onKeyDown={(e) => onRadioKeyDown(e, i, CHAT_ANSWERS.length, (j) => onAnswer(CHAT_ANSWERS[j].hasChat))}
                    className={`min-h-16 flex items-center justify-center gap-2 rounded-2xl border-2 px-3 text-xl font-bold transition-colors ${
                      selected ? 'border-indigo-500 ring-4 ring-indigo-200 bg-indigo-50 text-indigo-900' : 'border-slate-300 bg-white text-slate-700 hover:border-indigo-400'
                    }`}
                  >
                    {selected && <CheckIcon className="w-6 h-6 flex-shrink-0" />}
                    {a.label}
                  </button>
                );
              })}
            </div>
            {hasChat ? (
              <>
                <p className="text-lg text-slate-700 leading-relaxed">카카오톡 대화를 넣으면 그분의 말투 그대로 이야기해요.</p>
                <label className="flex items-center justify-center gap-2 min-h-14 rounded-2xl border-2 border-slate-300 bg-white text-lg font-semibold text-slate-700 cursor-pointer hover:border-indigo-400">
                  <input ref={chatInputRef} type="file" accept=".txt,text/plain" hidden onChange={(e) => onChatFile(e.target.files?.[0] ?? null)} />
                  <span aria-hidden>📎</span> 대화 파일(.txt) 고르기
                </label>
                <textarea
                  value={chatHistory}
                  onChange={(e) => {
                    setChatHistory(e.target.value);
                    if (chatFileName) setChatFileName('');
                  }}
                  rows={7}
                  placeholder="또는 대화 내용을 여기에 붙여 넣어 주세요."
                  className="w-full bg-white border-2 border-slate-300 rounded-2xl px-4 py-3 text-lg text-slate-900 placeholder-slate-400 focus:outline-none focus:border-indigo-500 resize-none leading-relaxed"
                />
                {(chatFileName || chatHistory) && (
                  <p className="flex justify-between text-base text-slate-600">
                    <span className="truncate">{chatFileName ? `📎 ${chatFileName}` : ''}</span>
                    <span className="flex-shrink-0">{chatHistory.length.toLocaleString()}자</span>
                  </p>
                )}
              </>
            ) : (
              <>
                {chatHistory.trim() && (
                  <p className="rounded-2xl px-4 py-3 bg-slate-100 text-base text-slate-700 leading-relaxed">{MSG_CHAT_UNUSED}</p>
                )}
                <p id="own-tone-label" className="text-lg font-semibold text-slate-800">
                  어떤 말투로 이야기할까요?
                </p>
                <TonePicker value={tone} onChange={setTone} labelledBy="own-tone-label" />
              </>
            )}
            {/* 화면 읽기 프로그램용 — "없어요"로 바꿨을 때 적어 둔 대화를 쓰지 않는다는 것을 한 번 알린다 */}
            <p className="sr-only" aria-live="polite">
              {!hasChat && chatHistory.trim() ? MSG_CHAT_UNUSED : ''}
            </p>
            <p className="rounded-2xl px-4 py-3 bg-amber-50 border border-amber-200 text-base text-amber-900 leading-relaxed">
              대화 내역과 통화 중 메시지는 답변을 만들려고 Google Gemini로 전송돼요. 사진·목소리·말투 요약은 이 게스트 계정에
              보관되고 30일 동안 쓰지 않으면 지워져요. 대화 원문은 저장하지 않아요.
            </p>
          </div>
        )}

        {step !== 3 && errorBox}
      </section>

      {/* 카메라가 켜진 동안은 숨긴다 — 어차피 누를 수 없고, 긴 카메라 패널의 "그만두기"를 가리지 않게 */}
      {!shooting && (
        <WizardNav
          showBack={step > 0}
          last={last}
          submitting={submitting}
          disabled={submitting || busy}
          onBack={onBack}
          onNext={last ? onSubmit : onNext}
        />
      )}
    </>
  );
}

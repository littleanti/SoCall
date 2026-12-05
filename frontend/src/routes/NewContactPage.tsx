// 새 연락처 — 4단계 마법사 (WIREFRAMES §4.3, LOG D26). 한 화면에 할 일 하나(P2).
// ① 이름 → ② 사진 → ③ 목소리 → ④ 대화 내역(선택) → "저장하고 전화 걸기" = POST /api/contacts → POST …/call → /call/:sid
// (예전 SetupPage 의 미리보기·.txt 첨부·크기 확인 로직을 단계로 나눠 옮겼다.)

import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import * as api from '@/lib/api';
import { parseKakaoChatTail, MAX_CHAT_CHARS } from '@/lib/chatFile';
import { useGuest } from '@/hooks/useGuest';
import { useToast } from '@/components/Toast';
import PageHeader from '@/components/PageHeader';
import { CheckIcon } from '@/components/icons';

// 서버 한도(backend/config.py MAX_PHOTO_BYTES·MAX_AUDIO_BYTES·MAX_NAME_CHARS)와 같게 — 올리기 전에 미리 알린다.
const MAX_PHOTO_MB = 15;
const MAX_AUDIO_MB = 30;
const MAX_NAME = 30;
const tooBig = (file: File, mb: number) => file.size > mb * 1024 * 1024;

const STEPS = [
  { title: '누구와 이야기할까요?' },
  { title: '그분의 사진을 골라 주세요' },
  { title: '그분의 목소리를 들려주세요' },
  { title: '나눈 대화가 있나요?' },
];

const inputClass =
  'w-full bg-white border-2 border-slate-300 rounded-2xl px-4 min-h-14 text-lg text-slate-900 placeholder-slate-400 focus:outline-none focus:border-indigo-500 transition-colors';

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

export default function NewContactPage() {
  const navigate = useNavigate();
  const { markGone } = useGuest();
  const { pushToast } = useToast();

  const [step, setStep] = useState(0);
  const [name, setName] = useState('');
  const [myName, setMyName] = useState('');
  const [photo, setPhoto] = useState<File | null>(null);
  const [photoPreview, setPhotoPreview] = useState('');
  const [audio, setAudio] = useState<File | null>(null);
  const [audioPreview, setAudioPreview] = useState('');
  const audioPreviewRef = useRef('');
  const [chatHistory, setChatHistory] = useState('');
  const [chatFileName, setChatFileName] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const photoInputRef = useRef<HTMLInputElement>(null);
  const audioInputRef = useRef<HTMLInputElement>(null);
  const chatInputRef = useRef<HTMLInputElement>(null);

  useEffect(
    () => () => {
      if (audioPreviewRef.current) URL.revokeObjectURL(audioPreviewRef.current);
    },
    [],
  );

  const goTo = (next: number) => {
    setError('');
    setStep(next);
    window.scrollTo({ top: 0 });
  };

  const onPhoto = (file: File | null) => {
    if (photoInputRef.current) photoInputRef.current.value = '';
    if (!file) return;
    setError('');
    if (tooBig(file, MAX_PHOTO_MB)) {
      setError(`사진이 너무 커요. ${MAX_PHOTO_MB}MB 이하로 골라 주세요.`);
      return;
    }
    setPhoto(file);
    const reader = new FileReader();
    reader.onload = (ev) => setPhotoPreview((ev.target?.result as string) ?? '');
    reader.readAsDataURL(file);
  };

  const onAudio = (file: File | null) => {
    if (audioInputRef.current) audioInputRef.current.value = '';
    if (!file) return;
    setError('');
    if (tooBig(file, MAX_AUDIO_MB)) {
      setError(`목소리 파일이 너무 커요. ${MAX_AUDIO_MB}MB 이하로 골라 주세요.`);
      return;
    }
    if (audioPreviewRef.current) URL.revokeObjectURL(audioPreviewRef.current);
    const url = URL.createObjectURL(file);
    audioPreviewRef.current = url;
    setAudio(file);
    setAudioPreview(url);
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

  /** 이 단계를 넘어가도 되는지 — 안 되면 문구. */
  const stepError = (i: number): string => {
    if (i === 0) {
      if (!name.trim()) return '상대방 이름을 적어 주세요.';
      if (name.trim().length > MAX_NAME || myName.trim().length > MAX_NAME) return `이름은 ${MAX_NAME}자까지 쓸 수 있어요.`;
    }
    if (i === 1 && !photo) return '사진을 골라 주세요.';
    if (i === 2 && !audio) return '목소리 파일을 골라 주세요.';
    return '';
  };

  const onNext = () => {
    const msg = stepError(step);
    if (msg) {
      setError(msg);
      return;
    }
    goTo(step + 1);
  };

  const onBack = () => (step === 0 ? navigate('/') : goTo(step - 1));

  const onSubmit = async () => {
    for (let i = 0; i < 3; i++) {
      const msg = stepError(i);
      if (msg) {
        goTo(i);
        setError(msg);
        return;
      }
    }
    setSubmitting(true);
    setError('');
    let contactId = '';
    try {
      const fd = new FormData();
      fd.append('photo', photo as File);
      fd.append('audio', audio as File);
      fd.append('name', name.trim());
      if (myName.trim()) fd.append('my_name', myName.trim());
      const chat = parseKakaoChatTail(chatHistory, MAX_CHAT_CHARS); // 붙여넣은 머리말 정리·말미 컷 (1회)
      if (chat.trim()) fd.append('chat_history', chat);
      contactId = (await api.createContact(fd)).id;
      const { session_id } = await api.callContact(contactId);
      navigate(`/call/${session_id}`, { replace: true });
    } catch (err) {
      setSubmitting(false);
      if (err instanceof api.ApiError && err.status === 401) {
        markGone();
        return;
      }
      if (contactId) {
        // 저장은 됐고 걸기만 실패 — 프로필로 보내 다시 걸 수 있게
        pushToast('연락처를 저장했어요. 전화는 다시 걸어 주세요.', 'info');
        navigate(`/contacts/${contactId}`, { replace: true });
        return;
      }
      const msg = err instanceof Error && err.message ? err.message : '저장하지 못했어요. 잠시 후 다시 시도해 주세요.';
      // 서버 검증 오류는 해당 단계로 돌아가 보여 준다 — 둘 다 언급하는 크기 초과(413)는 앞 단계(사진)로
      if (msg.includes('사진') || msg.includes('얼굴')) goTo(1);
      else if (msg.includes('목소리')) goTo(2);
      else if (msg.includes('이름')) goTo(0);
      setError(msg);
    }
  };

  const last = step === STEPS.length - 1;

  return (
    <>
      <PageHeader title="새 연락처" onBack={onBack} />
      <section className="max-w-lg mx-auto px-4 pt-5 pb-36 space-y-6">
        <div className="space-y-2" aria-label={`${STEPS.length}단계 중 ${step + 1}단계`}>
          <p className="text-base font-semibold text-indigo-700">
            {step + 1} / {STEPS.length} 단계
          </p>
          <div className="flex gap-1.5" aria-hidden>
            {STEPS.map((_, i) => (
              <span key={i} className={`h-2 flex-1 rounded-full ${i <= step ? 'bg-indigo-500' : 'bg-slate-200'}`} />
            ))}
          </div>
        </div>

        <h2 className="text-2xl font-bold text-slate-900">{STEPS[step].title}</h2>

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
            <label className="flex flex-col items-center justify-center gap-3 min-h-64 rounded-3xl border-2 border-dashed border-slate-300 bg-white text-slate-600 text-lg font-semibold cursor-pointer hover:border-indigo-400 overflow-hidden">
              <input ref={photoInputRef} type="file" accept="image/jpeg,image/png" hidden onChange={(e) => onPhoto(e.target.files?.[0] ?? null)} />
              {photoPreview ? (
                <img src={photoPreview} alt="고른 사진" className="max-h-72 w-full object-contain" />
              ) : (
                <>
                  <span className="text-5xl" aria-hidden>
                    📷
                  </span>
                  사진 고르기 (JPG · PNG)
                </>
              )}
            </label>
            {photo && (
              <button type="button" onClick={() => photoInputRef.current?.click()} className="w-full min-h-12 rounded-2xl border-2 border-slate-300 text-lg font-semibold text-slate-700">
                다른 사진 고르기
              </button>
            )}
            <Tips items={['정면을 바라보는 얼굴이 크게 나온 사진', '밝은 곳에서 찍은 사진', '여러 사람이 함께 나온 사진은 피해 주세요']} />
          </div>
        )}

        {step === 2 && (
          <div className="space-y-5">
            <label className="flex items-center justify-center gap-3 min-h-24 rounded-3xl border-2 border-dashed border-slate-300 bg-white text-slate-600 text-lg font-semibold cursor-pointer hover:border-indigo-400 px-4">
              <input ref={audioInputRef} type="file" accept="audio/*" hidden onChange={(e) => onAudio(e.target.files?.[0] ?? null)} />
              <span className="text-3xl" aria-hidden>
                🎙️
              </span>
              <span className="truncate">{audio ? '다른 녹음 고르기' : '녹음 파일 고르기'}</span>
            </label>
            {audio && audioPreview && (
              <div className="rounded-2xl bg-white border border-slate-200 p-4 space-y-3">
                <p className="text-lg text-slate-800 truncate">
                  <span aria-hidden>📎</span> {audio.name}
                </p>
                <audio controls src={audioPreview} className="w-full" />
              </div>
            )}
            <Tips items={['조용한 곳에서 녹음된 것', '그분 혼자 말씀하신 부분', '10초 이상 (wav · mp3 · m4a 등)']} />
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4">
            <p className="text-lg text-slate-700 leading-relaxed">
              카카오톡 대화를 넣으면 그분의 말투로 이야기해요. 없으면 따뜻한 기본 말투로 이야기해요.
            </p>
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
            <p className="rounded-2xl px-4 py-3 bg-amber-50 border border-amber-200 text-base text-amber-900 leading-relaxed">
              대화 내역과 통화 중 메시지는 답변을 만들려고 Google Gemini로 전송돼요. 사진·목소리·말투 요약은 이 게스트 계정에
              보관되고 30일 동안 쓰지 않으면 지워져요. 대화 원문은 저장하지 않아요.
            </p>
          </div>
        )}

        {error && (
          <div role="alert" className="rounded-2xl px-4 py-3 bg-red-50 border border-red-200 text-lg text-red-700">
            {error}
          </div>
        )}
      </section>

      {/* 하단 고정 이동 버튼 — 엄지가 닿는 곳, 56px */}
      <div className="fixed bottom-0 inset-x-0 bg-white/95 backdrop-blur border-t border-slate-200 pb-[env(safe-area-inset-bottom)]">
        <div className="max-w-lg mx-auto px-4 py-3 flex gap-3">
          {step > 0 && (
            <button type="button" onClick={onBack} disabled={submitting} className="flex-1 min-h-14 rounded-2xl border-2 border-slate-300 text-lg font-semibold text-slate-700 disabled:opacity-50">
              이전
            </button>
          )}
          <button
            type="button"
            onClick={last ? () => void onSubmit() : onNext}
            disabled={submitting}
            className={`flex-[2] min-h-14 rounded-2xl text-white text-lg font-semibold shadow-glow active:scale-[.98] disabled:opacity-60 transition-transform ${
              last ? 'bg-emerald-600' : 'bg-socall-gradient'
            }`}
          >
            {submitting ? '저장하고 있어요...' : last ? '저장하고 전화 걸기' : '다음'}
          </button>
        </div>
      </div>
    </>
  );
}

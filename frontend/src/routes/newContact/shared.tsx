// 새 연락처 두 갈래(기본으로 / 내 자료로, LOG D34)가 함께 쓰는 조각 — 진행 표시·하단 이동 버튼·라디오 화살표·저장 흐름.

import { useState, type KeyboardEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import * as api from '@/lib/api';
import { useGuest } from '@/hooks/useGuest';
import { useToast } from '@/components/Toast';

// 서버 한도(backend/config.py MAX_NAME_CHARS)와 같게.
export const MAX_NAME = 30;

export const inputClass =
  'w-full bg-white border-2 border-slate-300 rounded-2xl px-4 min-h-14 text-lg text-slate-900 placeholder-slate-400 focus:outline-none focus:border-indigo-500 transition-colors';

/** 이름 단계 검사 — 안 되면 문구. */
export function nameError(name: string, myName: string): string {
  if (!name.trim()) return '상대방 이름을 적어 주세요.';
  if (name.trim().length > MAX_NAME || myName.trim().length > MAX_NAME) return `이름은 ${MAX_NAME}자까지 쓸 수 있어요.`;
  return '';
}

export function StepProgress({ step, total }: { step: number; total: number }) {
  return (
    <div className="space-y-2" aria-label={`${total}단계 중 ${step + 1}단계`}>
      <p className="text-base font-semibold text-indigo-700">
        {step + 1} / {total} 단계
      </p>
      <div className="flex gap-1.5" aria-hidden>
        {Array.from({ length: total }, (_, i) => (
          <span key={i} className={`h-2 flex-1 rounded-full ${i <= step ? 'bg-indigo-500' : 'bg-slate-200'}`} />
        ))}
      </div>
    </div>
  );
}

/** 하단 고정 이동 버튼 — 엄지가 닿는 곳, 56px. */
export function WizardNav(props: {
  showBack: boolean;
  last: boolean;
  submitting: boolean;
  disabled: boolean;
  onBack: () => void;
  onNext: () => void;
}) {
  const { showBack, last, submitting, disabled, onBack, onNext } = props;
  return (
    <div className="fixed bottom-0 inset-x-0 bg-white/95 backdrop-blur border-t border-slate-200 pb-[env(safe-area-inset-bottom)]">
      <div className="max-w-lg mx-auto px-4 py-3 flex gap-3">
        {showBack && (
          <button type="button" onClick={onBack} disabled={disabled} className="flex-1 min-h-14 rounded-2xl border-2 border-slate-300 text-lg font-semibold text-slate-700 disabled:opacity-50">
            이전
          </button>
        )}
        <button
          type="button"
          onClick={onNext}
          disabled={disabled}
          className={`flex-[2] min-h-14 rounded-2xl text-white text-lg font-semibold shadow-glow active:scale-[.98] disabled:opacity-60 transition-transform ${
            last ? 'bg-emerald-600' : 'bg-socall-gradient'
          }`}
        >
          {submitting ? '저장하고 있어요...' : last ? '저장하고 전화 걸기' : '다음'}
        </button>
      </div>
    </div>
  );
}

/** 라디오 묶음의 화살표 키 — 다음/이전 라디오로 포커스를 옮기며 고른다(끝에서 돈다). Tab 은 고른 것 하나에만 멈춘다. */
export function onRadioKeyDown(e: KeyboardEvent<HTMLElement>, index: number, count: number, select: (i: number) => void) {
  const delta = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
  if (!delta) return;
  e.preventDefault();
  const j = (index + delta + count) % count;
  e.currentTarget.closest('[role="radiogroup"]')?.querySelectorAll<HTMLElement>('[role="radio"]')[j]?.focus();
  select(j);
}

/** 서버 오류 문구가 가리키는 단계(사진·목소리·이름) — 그 단계로 돌아가 보여 준다. */
export interface StepMap {
  name: number;
  photo: number;
  voice: number;
}

// 저장(POST /api/contacts) → 전화 걸기(POST …/call) → /call/:sid. prepare 가 던지면 그 문구를 지금 단계에 보여 준다.
// mediaError 를 주면 사진·목소리 서버 오류는 그 문구로 바꿔 보여 준다(올린 파일이 아닌 기본으로 만들기 — 업로드 안내가 맞지 않다).
export function useSubmitContact(steps: StepMap, goTo: (i: number) => void, setError: (msg: string) => void, mediaError?: string) {
  const navigate = useNavigate();
  const { markGone } = useGuest();
  const { pushToast } = useToast();
  const [submitting, setSubmitting] = useState(false);

  const submit = async (prepare: () => Promise<FormData>) => {
    setSubmitting(true);
    setError('');
    let fd: FormData;
    try {
      fd = await prepare();
    } catch (err) {
      setSubmitting(false);
      setError(err instanceof Error && err.message ? err.message : '저장하지 못했어요. 잠시 후 다시 시도해 주세요.');
      return;
    }
    let contactId = '';
    try {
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
      // 서버 검증 오류는 해당 단계로 돌아가 보여 준다 — 둘 다 언급하는 크기 초과(413)는 사진 단계로
      const isPhoto = msg.includes('사진') || msg.includes('얼굴');
      const isVoice = !isPhoto && msg.includes('목소리');
      if (isPhoto) goTo(steps.photo);
      else if (isVoice) goTo(steps.voice);
      else if (msg.includes('이름')) goTo(steps.name);
      setError(mediaError && (isPhoto || isVoice) ? mediaError : msg);
    }
  };

  return { submitting, submit };
}

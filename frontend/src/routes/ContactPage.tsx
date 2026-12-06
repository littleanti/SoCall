// 연락처 프로필 (WIREFRAMES §4.4, LOG D26) — 큰 사진·이름·통화 기록 + "영상통화 걸기", 아래에 삭제(2단계 확인).

import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import * as api from '@/lib/api';
import { relativeTime } from '@/lib/format';
import { toneLabel } from '@/lib/defaults';
import { useGuest } from '@/hooks/useGuest';
import { useCallContact } from '@/hooks/useCallContact';
import { useTwoStep } from '@/hooks/useTwoStep';
import { useToast } from '@/components/Toast';
import PageHeader from '@/components/PageHeader';
import ContactAvatar from '@/components/ContactAvatar';
import { PhoneIcon } from '@/components/icons';
import { contactSubtitle } from '@/routes/HomePage';

const POLL_MS = 3000;

export default function ContactPage() {
  const { contactId = '' } = useParams<{ contactId: string }>();
  const navigate = useNavigate();
  const { markGone } = useGuest();
  const { pushToast } = useToast();
  const { calling, call } = useCallContact();
  const [contact, setContact] = useState<api.Contact | null>(null);
  const [missing, setMissing] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [deleting, setDeleting] = useState(false);

  const load = useCallback(async () => {
    try {
      setContact(await api.getContact(contactId));
      setLoadError('');
    } catch (err) {
      if (err instanceof api.ApiError && err.status === 401) {
        markGone();
        return;
      }
      if (err instanceof api.ApiError && err.status === 404) {
        setMissing(true);
        return;
      }
      setLoadError('연락처를 불러오지 못했어요.');
    }
  }, [contactId, markGone]);

  useEffect(() => {
    void load();
  }, [load]);

  const preparing = contact?.state === 'preparing';
  useEffect(() => {
    if (!preparing) return;
    const id = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(id);
  }, [preparing, load]);

  const remove = useCallback(async () => {
    setDeleting(true);
    try {
      await api.deleteContact(contactId);
      pushToast('연락처를 지웠어요.', 'info');
      navigate('/', { replace: true });
    } catch (err) {
      setDeleting(false);
      if (err instanceof api.ApiError && err.status === 401) {
        markGone();
        return;
      }
      pushToast(err instanceof Error && err.message ? err.message : '지우지 못했어요.', 'error');
    }
  }, [contactId, navigate, markGone, pushToast]);
  const [armed, pressDelete] = useTwoStep(() => void remove());

  const back = () => navigate('/');

  if (missing) {
    return (
      <>
        <PageHeader onBack={back} />
        <section className="max-w-lg mx-auto px-6 py-16 text-center space-y-6">
          <p className="text-2xl font-bold text-slate-900">연락처를 찾을 수 없어요</p>
          <p className="text-lg text-slate-600">지워졌거나 다른 브라우저에서 만든 연락처예요.</p>
          <button type="button" onClick={back} className="w-full min-h-14 rounded-2xl bg-socall-gradient text-white text-lg font-semibold">
            홈으로
          </button>
        </section>
      </>
    );
  }

  if (!contact) {
    return (
      <>
        <PageHeader onBack={back} />
        <section className="max-w-lg mx-auto px-6 py-16 text-center space-y-4">
          {loadError ? (
            <>
              <p className="text-lg text-red-700">{loadError}</p>
              <button type="button" onClick={() => void load()} className="min-h-12 px-6 rounded-xl border-2 border-slate-300 text-lg font-semibold">
                다시 시도
              </button>
            </>
          ) : (
            <p className="text-lg text-slate-500">불러오고 있어요...</p>
          )}
        </section>
      </>
    );
  }

  const sub = contactSubtitle(contact);
  const history = contact.last_called_at
    ? `${relativeTime(contact.last_called_at)} 통화 · 모두 ${contact.call_count}번`
    : '아직 통화 전이에요';

  return (
    <>
      <PageHeader onBack={back} />
      <section className="max-w-lg mx-auto px-6 pt-4 pb-10 space-y-6">
        <div className="flex flex-col items-center text-center gap-3">
          <ContactAvatar contactId={contact.id} name={contact.name} size={160} />
          <h1 className="text-3xl font-bold text-slate-900 break-all">{contact.name}</h1>
          <p className="text-lg text-slate-600">{history}</p>
        </div>

        {contact.state !== 'ready' && (
          <div
            role="status"
            className={`rounded-2xl px-4 py-3 text-lg ${
              contact.state === 'error' ? 'bg-red-50 border border-red-200 text-red-700' : 'bg-indigo-50 border border-indigo-200 text-indigo-800'
            }`}
          >
            {contact.state === 'error' ? contact.error || sub.text : `${sub.text} — 처음 한 번만 1분쯤 걸려요`}
          </div>
        )}

        <ul className="rounded-2xl bg-white border border-slate-200 divide-y divide-slate-100 text-lg">
          <li className="flex items-start gap-3 px-4 py-3.5">
            <span aria-hidden>💬</span>
            <span className="text-slate-800">
              {contact.persona_analyzed ? '나눈 대화에서 말투를 익혔어요' : `${toneLabel(contact.speech_style)} 말투로 이야기해요`}
            </span>
          </li>
          {contact.my_name && (
            <li className="flex items-start gap-3 px-4 py-3.5">
              <span aria-hidden>🙋</span>
              <span className="text-slate-800">나를 "{contact.my_name}"(이)라고 불러요</span>
            </li>
          )}
        </ul>

        <button
          type="button"
          onClick={() => void call(contact.id)}
          disabled={calling !== null || deleting}
          className="w-full min-h-16 flex items-center justify-center gap-3 rounded-2xl bg-emerald-600 hover:bg-emerald-700 text-white text-xl font-bold shadow-soft active:scale-[.98] disabled:opacity-60 transition"
        >
          <PhoneIcon className="w-7 h-7" />
          {calling ? '연결하고 있어요...' : '영상통화 걸기'}
        </button>

        <div className="pt-6 border-t border-slate-200">
          <button
            type="button"
            onClick={pressDelete}
            disabled={deleting}
            className={`w-full min-h-14 rounded-2xl text-lg font-semibold transition-colors disabled:opacity-60 ${
              armed ? 'bg-red-600 text-white animate-pulse' : 'border-2 border-red-200 text-red-600 hover:bg-red-50'
            }`}
          >
            {deleting ? '지우고 있어요...' : armed ? '한 번 더 누르면 지워져요' : '연락처 삭제'}
          </button>
          <p className="mt-2 text-base text-slate-500 text-center">사진·목소리·말투 요약이 모두 지워져요.</p>
        </div>
      </section>
    </>
  );
}

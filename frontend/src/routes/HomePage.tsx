// 홈 = 연락처 목록 (WIREFRAMES §4.2, LOG D26) — 카카오톡 친구 탭처럼 첫 화면은 사람 목록.
// 카드 탭 = 프로필, 초록 원 = 바로 영상통화. 준비 중인 연락처가 있으면 3초마다 다시 읽는다.

import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import * as api from '@/lib/api';
import { relativeTime } from '@/lib/format';
import { useGuest } from '@/hooks/useGuest';
import { useCallContact } from '@/hooks/useCallContact';
import PageHeader from '@/components/PageHeader';
import ContactAvatar from '@/components/ContactAvatar';
import { GearIcon, PhoneIcon, PlusIcon } from '@/components/icons';

const POLL_MS = 3000;

export function contactSubtitle(c: api.Contact): { text: string; tone: 'muted' | 'busy' | 'error' } {
  if (c.state === 'preparing') {
    const step = !c.persona_done && c.idle_done === 0 ? '말투 익히는 중' : `얼굴 ${Math.min(c.idle_done + 1, c.idle_total)}/${c.idle_total}`;
    return { text: `준비 중 · ${step}`, tone: 'busy' };
  }
  if (c.state === 'error') return { text: '준비하지 못했어요 · 다시 걸면 다시 준비해요', tone: 'error' };
  if (!c.last_called_at) return { text: '아직 통화 전', tone: 'muted' };
  return { text: `${relativeTime(c.last_called_at)} 통화 · ${c.call_count}번`, tone: 'muted' };
}

export default function HomePage() {
  const navigate = useNavigate();
  const { markGone } = useGuest();
  const { calling, call } = useCallContact();
  const [contacts, setContacts] = useState<api.Contact[] | null>(null);
  const [loadError, setLoadError] = useState('');

  const load = useCallback(async () => {
    try {
      setContacts(await api.listContacts());
      setLoadError('');
    } catch (err) {
      if (err instanceof api.ApiError && err.status === 401) {
        markGone();
        return;
      }
      setLoadError('연락처를 불러오지 못했어요.');
    }
  }, [markGone]);

  useEffect(() => {
    void load();
  }, [load]);

  const preparing = contacts?.some((c) => c.state === 'preparing') ?? false;
  useEffect(() => {
    if (!preparing) return;
    const id = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(id);
  }, [preparing, load]);

  return (
    <>
      <PageHeader
        left={
          <span className="flex items-center gap-2 pl-2">
            <img src="/logo.svg" alt="" className="h-8 w-8" />
            <span className="text-lg font-bold text-slate-900">SoCall</span>
          </span>
        }
        right={
          <Link
            to="/settings"
            className="inline-flex items-center gap-1.5 min-h-12 px-3 rounded-xl text-lg font-medium text-slate-700 hover:bg-slate-100"
          >
            <GearIcon className="w-6 h-6" />
            설정
          </Link>
        }
      />
      <section className="max-w-lg mx-auto px-4 py-6 space-y-4">
        <h2 className="text-2xl font-bold text-slate-900">오늘은 누구와 이야기할까요?</h2>

        {loadError && (
          <div className="rounded-2xl px-4 py-3 bg-red-50 border border-red-200 text-lg text-red-700 flex items-center justify-between gap-3">
            {loadError}
            <button type="button" onClick={() => void load()} className="min-h-12 px-4 rounded-xl bg-white border border-red-200 font-semibold">
              다시 시도
            </button>
          </div>
        )}

        {contacts === null && !loadError && <p className="text-lg text-slate-500 py-8 text-center">불러오고 있어요...</p>}

        {contacts && contacts.length === 0 && <EmptyState onCreate={() => navigate('/contacts/new')} />}

        {contacts && contacts.length > 0 && (
          <>
            <ul className="space-y-3">
              {contacts.map((c) => {
                const sub = contactSubtitle(c);
                return (
                  <li key={c.id} className="flex items-center gap-3 rounded-2xl bg-white border border-slate-200 shadow-soft-sm p-3">
                    <Link to={`/contacts/${c.id}`} className="flex items-center gap-4 flex-1 min-w-0 min-h-16 rounded-xl">
                      <ContactAvatar contactId={c.id} name={c.name} size={64} />
                      <span className="min-w-0">
                        <span className="block text-xl font-bold text-slate-900 truncate">{c.name}</span>
                        <span
                          className={`block text-base truncate ${
                            sub.tone === 'error' ? 'text-red-600' : sub.tone === 'busy' ? 'text-indigo-600' : 'text-slate-600'
                          }`}
                        >
                          {sub.tone === 'busy' && <span className="inline-block w-2 h-2 mr-1.5 rounded-full bg-indigo-500 animate-pulse align-middle" />}
                          {sub.text}
                        </span>
                      </span>
                    </Link>
                    <button
                      type="button"
                      onClick={() => void call(c.id)}
                      disabled={calling !== null}
                      aria-label={`${c.name}에게 영상통화`}
                      className="flex-shrink-0 flex flex-col items-center justify-center w-16 h-16 rounded-full bg-emerald-500 text-white shadow-soft hover:bg-emerald-600 active:scale-95 disabled:opacity-50 transition"
                    >
                      <PhoneIcon className="w-7 h-7" />
                      <span className="text-xs font-semibold mt-0.5">{calling === c.id ? '연결 중' : '영상통화'}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
            <Link
              to="/contacts/new"
              className="flex items-center justify-center gap-2 min-h-16 rounded-2xl border-2 border-dashed border-slate-300 text-lg font-semibold text-slate-700 hover:border-indigo-400 hover:text-indigo-600 bg-white/60"
            >
              <PlusIcon className="w-6 h-6" />
              새 연락처 만들기
            </Link>
          </>
        )}
      </section>
    </>
  );
}

function EmptyState({ onCreate }: { onCreate: () => void }) {
  const steps = ['그분의 사진을 골라요', '목소리 녹음을 올려요', '나눈 대화가 있으면 넣어요 (선택)'];
  return (
    <div className="rounded-2xl bg-white border border-slate-200 shadow-soft-sm p-6 space-y-5 text-center">
      <div className="text-5xl" aria-hidden>
        📞
      </div>
      <div className="space-y-1">
        <p className="text-xl font-bold text-slate-900">아직 만든 연락처가 없어요</p>
        <p className="text-lg text-slate-600">세 가지만 준비하면 바로 통화할 수 있어요</p>
      </div>
      <ol className="text-left space-y-2">
        {steps.map((s, i) => (
          <li key={s} className="flex items-center gap-3 text-lg text-slate-800">
            <span className="flex-shrink-0 w-8 h-8 rounded-full bg-indigo-100 text-indigo-700 font-bold flex items-center justify-center">
              {i + 1}
            </span>
            {s}
          </li>
        ))}
      </ol>
      <button
        type="button"
        onClick={onCreate}
        className="w-full min-h-14 rounded-2xl bg-socall-gradient text-white text-lg font-semibold shadow-glow active:scale-[.98] transition-transform"
      >
        첫 연락처 만들기
      </button>
    </div>
  );
}

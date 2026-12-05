// 설정 (WIREFRAMES §4.7, LOG D26) — 글자 크기 · 내 게스트 계정 · 데이터 안내 · 모든 데이터 지우기(2단계 확인).

import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { FONT_SCALES, getFontScale, setFontScale, type FontScale } from '@/lib/fontScale';
import { isoDate } from '@/lib/format';
import { useGuest } from '@/hooks/useGuest';
import { useTwoStep } from '@/hooks/useTwoStep';
import { useToast } from '@/components/Toast';
import PageHeader from '@/components/PageHeader';
import { CheckIcon } from '@/components/icons';

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl bg-white border border-slate-200 shadow-soft-sm p-5 space-y-4">
      <h2 className="text-xl font-bold text-slate-900">{title}</h2>
      {children}
    </section>
  );
}

export default function SettingsPage() {
  const navigate = useNavigate();
  const { info, refresh, removeAll } = useGuest();
  const { pushToast } = useToast();
  const [scale, setScale] = useState<FontScale>(getFontScale);
  const [removing, setRemoving] = useState(false);

  useEffect(() => {
    void refresh(); // 연락처 수를 최신으로
  }, [refresh]);

  const pickScale = (s: FontScale) => {
    setFontScale(s);
    setScale(s);
  };

  const wipe = useCallback(async () => {
    setRemoving(true);
    try {
      await removeAll();
      pushToast('모든 데이터를 지웠어요.', 'info');
      navigate('/welcome', { replace: true });
    } catch (err) {
      setRemoving(false);
      pushToast(err instanceof Error && err.message ? err.message : '지우지 못했어요. 잠시 후 다시 시도해 주세요.', 'error');
    }
  }, [removeAll, navigate, pushToast]);
  const [armed, pressWipe] = useTwoStep(() => void wipe());

  return (
    <>
      <PageHeader title="설정" onBack={() => navigate('/')} />
      <div className="max-w-lg mx-auto px-4 py-6 space-y-5">
        <Card title="글자 크기">
          <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="글자 크기">
            {FONT_SCALES.map((f) => {
              const on = f.value === scale;
              return (
                <button
                  key={f.value}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  onClick={() => pickScale(f.value)}
                  className={`min-h-16 rounded-2xl border-2 font-semibold flex flex-col items-center justify-center gap-0.5 transition-colors ${f.sample} ${
                    on ? 'border-indigo-500 bg-indigo-50 text-indigo-700' : 'border-slate-300 text-slate-700 hover:border-indigo-300'
                  }`}
                >
                  <span className="leading-none">가</span>
                  <span className="text-sm flex items-center gap-1">
                    {on && <CheckIcon className="w-4 h-4" />}
                    {f.label}
                  </span>
                </button>
              );
            })}
          </div>
          <p className="text-lg text-slate-700">이 글씨 크기로 보여요.</p>
        </Card>

        <Card title="내 계정">
          <dl className="space-y-2 text-lg">
            <div className="flex justify-between gap-3">
              <dt className="text-slate-600">게스트 계정</dt>
              <dd className="text-slate-900 font-medium">{info ? `${isoDate(info.created_at)}에 시작` : '—'}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-slate-600">만든 연락처</dt>
              <dd className="text-slate-900 font-medium">{info ? `${info.contact_count}명` : '—'}</dd>
            </div>
          </dl>
          <p className="text-base text-slate-600 leading-relaxed">
            가입 없이 이 브라우저에만 연결된 계정이에요. 다른 기기나 브라우저에서는 보이지 않아요.
          </p>
        </Card>

        <Card title="내 데이터">
          <ul className="space-y-2 text-base text-slate-700 leading-relaxed list-disc pl-5">
            <li>사진·목소리·말투 요약은 이 계정에 보관돼요.</li>
            <li>카카오톡 대화 원문은 저장하지 않아요.</li>
            <li>대화 내역과 통화 중 메시지는 답변을 만들려고 Google Gemini로 전송돼요.</li>
            <li>30일 동안 쓰지 않으면 계정과 데이터가 자동으로 지워져요.</li>
          </ul>
          <button
            type="button"
            onClick={pressWipe}
            disabled={removing}
            className={`w-full min-h-14 rounded-2xl text-lg font-semibold transition-colors disabled:opacity-60 ${
              armed ? 'bg-red-600 text-white animate-pulse' : 'border-2 border-red-200 text-red-600 hover:bg-red-50'
            }`}
          >
            {removing ? '지우고 있어요...' : armed ? '한 번 더 누르면 모두 지워져요' : '모든 데이터 지우기'}
          </button>
        </Card>

        <p className="text-center text-base text-slate-500">SoCall · 게스트 모드</p>
      </div>
    </>
  );
}

// 시작 화면 (WIREFRAMES §4.1, LOG D26) — 가입 없이 "게스트로 시작하기" 하나.

import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useGuest } from '@/hooks/useGuest';
import { useToast } from '@/components/Toast';

const FEATURES = [
  { icon: '📷', text: '사진 한 장과 목소리만 있으면 돼요' },
  { icon: '💬', text: '나눈 대화에서 그분의 말투를 익혀요' },
  { icon: '🔒', text: '가입 없이 바로 시작해요' },
];

export default function WelcomePage() {
  const { start } = useGuest();
  const navigate = useNavigate();
  const { pushToast } = useToast();
  const [busy, setBusy] = useState(false);

  const onStart = async () => {
    setBusy(true);
    try {
      await start();
      navigate('/', { replace: true });
    } catch (err) {
      pushToast(err instanceof Error && err.message ? err.message : '시작하지 못했어요. 잠시 후 다시 눌러 주세요.', 'error');
      setBusy(false);
    }
  };

  return (
    <section className="min-h-dvh max-w-lg mx-auto px-6 py-10 flex flex-col justify-center gap-8">
      <div className="text-center space-y-4">
        <img src="/logo.svg" alt="" className="h-[4.5rem] w-[4.5rem] mx-auto" />
        <h1 className="text-3xl font-bold leading-snug text-slate-900">
          보고 싶은 사람과
          <br />
          다시 영상통화해요
        </h1>
        <p className="text-lg text-slate-600 leading-relaxed">
          사진과 목소리로 그리운 사람을
          <br />
          다시 만나는 AI 말벗이에요
        </p>
      </div>

      <ul className="rounded-2xl bg-white border border-slate-200 shadow-soft-sm divide-y divide-slate-100">
        {FEATURES.map((f) => (
          <li key={f.text} className="flex items-center gap-4 px-5 py-4 text-lg text-slate-800">
            <span aria-hidden className="text-2xl">
              {f.icon}
            </span>
            {f.text}
          </li>
        ))}
      </ul>

      <div className="space-y-3">
        <button
          type="button"
          onClick={onStart}
          disabled={busy}
          className="w-full min-h-14 rounded-2xl bg-socall-gradient text-white text-lg font-semibold shadow-glow active:scale-[.98] disabled:opacity-60 transition-transform"
        >
          {busy ? '준비하고 있어요...' : '게스트로 시작하기'}
        </button>
        <p className="text-base text-slate-500 text-center leading-relaxed">
          이 브라우저에 게스트 계정이 만들어져요.
          <br />
          30일 동안 쓰지 않으면 자동으로 지워져요.
        </p>
      </div>
    </section>
  );
}

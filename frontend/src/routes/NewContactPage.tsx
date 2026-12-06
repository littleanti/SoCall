// 새 연락처 — 먼저 "어떻게 만들까요?"를 묻는다(LOG D34).
// 기본으로 바로 만들기(DefaultWizard: 준비된 인물 사진·목소리·말투) / 내 자료로 만들기(OwnDataWizard: 이름·사진·목소리·대화).
// 한 번 들어간 갈래는 숨겨 둘 뿐 지우지 않는다 — 첫 단계에서 뒤로 왔다가 다시 들어가도 적은 것이 남는다.

import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import PageHeader from '@/components/PageHeader';
import DefaultWizard from '@/routes/newContact/DefaultWizard';
import OwnDataWizard from '@/routes/newContact/OwnDataWizard';

type Mode = 'choose' | 'default' | 'own';

const CHOICES: { mode: Exclude<Mode, 'choose'>; title: string; description: string }[] = [
  { mode: 'default', title: '기본으로 바로 만들기', description: '사진·목소리·말투를 준비된 것 중에서 골라요. 자료가 없어도 돼요.' },
  { mode: 'own', title: '내 자료로 만들기', description: '그분의 사진·목소리·대화를 넣어요.' },
];

export default function NewContactPage() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode>('choose');
  const [visited, setVisited] = useState<Record<Exclude<Mode, 'choose'>, boolean>>({ default: false, own: false });
  const cardRefs = useRef<Partial<Record<Exclude<Mode, 'choose'>, HTMLButtonElement | null>>>({});
  const cameFromRef = useRef<Exclude<Mode, 'choose'> | null>(null); // 뒤로 왔을 때 포커스를 돌려줄 카드

  const open = (next: Mode) => {
    if (next !== 'choose') setVisited((v) => ({ ...v, [next]: true }));
    setMode(next);
    window.scrollTo({ top: 0 });
  };
  const toChoice = () => {
    if (mode !== 'choose') cameFromRef.current = mode;
    open('choose');
  };

  // 갈래 첫 단계에서 뒤로 오면 그 갈래 카드로 포커스(누른 뒤로 버튼이 사라져 body 로 떨어지지 않게)
  useEffect(() => {
    if (mode !== 'choose' || !cameFromRef.current) return;
    cardRefs.current[cameFromRef.current]?.focus();
    cameFromRef.current = null;
  }, [mode]);

  return (
    <>
      {mode === 'choose' && (
        <>
          <PageHeader title="새 연락처" onBack={() => navigate('/')} />
          <section className="max-w-lg mx-auto px-4 pt-6 pb-12 space-y-5">
            <h2 className="text-2xl font-bold text-slate-900">어떻게 만들까요?</h2>
            {CHOICES.map((c) => (
              <button
                key={c.mode}
                ref={(el) => {
                  cardRefs.current[c.mode] = el;
                }}
                type="button"
                onClick={() => open(c.mode)}
                className="w-full min-h-32 rounded-3xl border-2 border-slate-300 bg-white px-5 py-5 text-left space-y-2 shadow-sm hover:border-indigo-400 active:scale-[.99] transition-transform"
              >
                <span className="block text-xl font-bold text-indigo-700">{c.title}</span>
                <span className="block text-lg text-slate-700 leading-relaxed">{c.description}</span>
              </button>
            ))}
          </section>
        </>
      )}
      {visited.default && (
        <div hidden={mode !== 'default'}>
          <DefaultWizard active={mode === 'default'} onExit={toChoice} />
        </div>
      )}
      {visited.own && (
        <div hidden={mode !== 'own'}>
          <OwnDataWizard active={mode === 'own'} onExit={toChoice} />
        </div>
      )}
    </>
  );
}

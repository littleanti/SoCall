// 새 연락처 — 기본으로 바로 만들기(LOG D34). 자료가 없어도 준비된 것 중에서 고른다.
// ① 누구로 만들까요?(어린이 2·어른 2) → ② 목소리 고르기(들어 보기) → ③ 말투 고르기 → ④ 이름 → "저장하고 전화 걸기".
// 저장할 때 고른 사진·목소리 파일을 받아 평소처럼 photo·audio 로 올리고 speech_style 을 함께 보낸다.
// character(어린이 말투)는 어린이를 골랐을 때만 보낸다 — 어른은 이름과 고른 말투대로 말한다.
// 들어 보기는 한 번에 하나만 — 단계를 옮기거나, 화면이 가려지거나, 페이지를 떠나면 멈춘다.

import { useCallback, useEffect, useRef, useState } from 'react';
import { DEFAULT_TONE, PEOPLE, VOICES, type PersonId, type ToneId, type VoiceId } from '@/lib/defaults';
import PageHeader from '@/components/PageHeader';
import { CheckIcon } from '@/components/icons';
import TonePicker from './TonePicker';
import { MAX_NAME, StepProgress, WizardNav, inputClass, nameError, onRadioKeyDown, useSubmitContact } from './shared';

const STEPS = [{ title: '누구로 만들까요?' }, { title: '목소리 고르기' }, { title: '말투 고르기' }, { title: '이름' }];
const FILES_FAILED = '준비된 사진이나 목소리를 불러오지 못했어요. 잠시 뒤 다시 해 주세요.';
const HEADING_ID = 'default-step-title';

// 준비된 파일을 받아 File 로 — 없는 경로는 서버가 index.html(200)로 답하므로 형식까지 본다.
async function fetchFile(url: string, fileName: string, type: string): Promise<File> {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`${url} ${resp.status}`);
  const blob = await resp.blob();
  if (!blob.type.startsWith(type.split('/')[0] + '/')) throw new Error(`${url} type ${blob.type}`);
  return new File([blob], fileName, { type });
}

export default function DefaultWizard({ active, onExit }: { active: boolean; onExit: () => void }) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  // 고르기 화면에서 들어오면 단계 제목으로 포커스 — 누른 카드가 사라져 body 로 떨어지지 않게(단계 이동 때는 그대로)
  useEffect(() => {
    if (active) headingRef.current?.focus();
  }, [active]);
  const [step, setStep] = useState(0);
  const [person, setPerson] = useState<PersonId | null>(null);
  const [voice, setVoice] = useState<VoiceId | null>(null);
  const [tone, setTone] = useState<ToneId>(DEFAULT_TONE);
  const [name, setName] = useState('');
  const [myName, setMyName] = useState('');
  const [error, setError] = useState('');
  const [playing, setPlaying] = useState<VoiceId | null>(null);
  const previewRef = useRef<HTMLAudioElement | null>(null);

  const personInfo = PEOPLE.find((p) => p.id === person);
  const personVoices = VOICES.filter((v) => v.person === person);

  const stopPreview = useCallback(() => {
    const a = previewRef.current;
    previewRef.current = null;
    if (a) {
      a.onended = null;
      a.onerror = null;
      a.pause();
      a.removeAttribute('src'); // 받던 것까지 놓는다
      a.load();
    }
    setPlaying(null);
  }, []);

  // 화면이 가려지거나 페이지를 떠나면 들어 보기를 멈춘다.
  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden) stopPreview();
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
      stopPreview();
    };
  }, [stopPreview]);

  const togglePreview = (id: VoiceId, url: string) => {
    const wasPlaying = playing === id;
    stopPreview();
    if (wasPlaying) return;
    const a = new Audio(url);
    const fail = (err: unknown) => {
      // 멈추기·다른 목소리로 바꾸며 끊긴 재생(AbortError)은 실패가 아니다
      if (previewRef.current !== a || (err as { name?: string } | null)?.name === 'AbortError') return;
      console.warn('Default voice preview failed:', err);
      stopPreview();
      setError(FILES_FAILED);
    };
    a.onended = () => {
      if (previewRef.current === a) stopPreview();
    };
    a.onerror = () => fail(a.error);
    previewRef.current = a;
    setPlaying(id);
    setError('');
    a.play().catch(fail);
  };

  const goTo = (next: number) => {
    stopPreview();
    setError('');
    setStep(next);
    window.scrollTo({ top: 0 });
  };
  const { submitting, submit } = useSubmitContact({ name: 3, photo: 0, voice: 1 }, goTo, setError, FILES_FAILED);

  // 인물을 바꾸면 목소리는 그 인물의 첫째로 돌아간다.
  const pickPerson = (id: PersonId) => {
    if (id === person) return;
    stopPreview();
    setPerson(id);
    setVoice(VOICES.find((v) => v.person === id)?.id ?? null);
    setError('');
  };

  /** 이 단계를 넘어가도 되는지 — 안 되면 문구. */
  const stepError = (i: number): string => {
    if (i === 0 && !person) return '누구로 만들지 골라 주세요.';
    if (i === 1 && !voice) return '목소리를 골라 주세요.';
    if (i === 3) return nameError(name, myName);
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

  const onBack = () => (step === 0 ? onExit() : goTo(step - 1)); // 첫 단계에서 뒤로 = 고르기 화면(고른 것은 남는다)

  const onSubmit = () => {
    for (const i of [0, 1, 3]) {
      const msg = stepError(i);
      if (msg) {
        goTo(i);
        setError(msg);
        return;
      }
    }
    const c = personInfo;
    const v = VOICES.find((x) => x.id === voice);
    if (!c || !v) return;
    void submit(async () => {
      let photo: File;
      let audio: File;
      try {
        [photo, audio] = await Promise.all([
          fetchFile(c.photo, `default-${c.id}.jpg`, 'image/jpeg'),
          fetchFile(v.url, `default-${v.id}.mp3`, 'audio/mpeg'),
        ]);
      } catch (err) {
        console.warn('Default files load failed:', err);
        throw new Error(FILES_FAILED);
      }
      const fd = new FormData();
      fd.append('photo', photo);
      fd.append('audio', audio);
      fd.append('name', name.trim());
      if (myName.trim()) fd.append('my_name', myName.trim());
      fd.append('speech_style', tone);
      if (c.character) fd.append('character', c.character); // 어린이만 — 어른은 보내지 않는다
      return fd;
    });
  };

  const last = step === STEPS.length - 1;

  return (
    <>
      <PageHeader title="새 연락처" onBack={onBack} backDisabled={submitting} />
      <section className="max-w-lg mx-auto px-4 pt-5 pb-36 space-y-6">
        <StepProgress step={step} total={STEPS.length} />

        <h2 id={HEADING_ID} ref={headingRef} tabIndex={-1} className="text-2xl font-bold text-slate-900 focus:outline-none">
          {STEPS[step].title}
        </h2>

        {step === 0 && (
          <div className="space-y-3">
            <div role="radiogroup" aria-labelledby={HEADING_ID} className="grid grid-cols-2 gap-3">
              {PEOPLE.map((c, i) => {
                const selected = person === c.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    tabIndex={(person ? selected : i === 0) ? 0 : -1}
                    onClick={() => pickPerson(c.id)}
                    onKeyDown={(e) => onRadioKeyDown(e, i, PEOPLE.length, (j) => pickPerson(PEOPLE[j].id))}
                    className={`relative rounded-2xl border-2 bg-white p-2 space-y-2 text-lg font-semibold text-slate-800 transition-colors ${
                      selected ? 'border-indigo-500 ring-4 ring-indigo-200' : 'border-slate-300 hover:border-indigo-400'
                    }`}
                  >
                    <img src={c.photo} alt="" onError={() => setError(FILES_FAILED)} className="w-full aspect-square object-cover rounded-xl bg-slate-100" />
                    <span className="block">{c.label}</span>
                    {selected && (
                      <span className="absolute top-3 right-3 w-10 h-10 rounded-full bg-indigo-600 text-white flex items-center justify-center shadow" aria-hidden>
                        <CheckIcon className="w-6 h-6" />
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
            <p className="text-base text-slate-600">AI가 만든 가상 인물이에요.</p>
          </div>
        )}

        {step === 1 && (
          <div className="space-y-3">
            {/* 라디오 묶음에는 라디오만 둔다 — 들어 보기 버튼은 옆 칸에 같은 높이(h-16)로 줄을 맞춘다 */}
            <div className="flex gap-3">
              <div role="radiogroup" aria-labelledby={HEADING_ID} className="flex-1 min-w-0 space-y-3">
                {personVoices.map((v, i) => {
                  const selected = voice === v.id;
                  return (
                    <button
                      key={v.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      tabIndex={selected ? 0 : -1}
                      onClick={() => setVoice(v.id)}
                      onKeyDown={(e) => onRadioKeyDown(e, i, personVoices.length, (j) => setVoice(personVoices[j].id))}
                      className={`w-full h-16 flex items-center gap-3 rounded-2xl border-2 bg-white px-3 text-left text-lg font-semibold text-slate-900 transition-colors ${
                        selected ? 'border-indigo-500 ring-4 ring-indigo-200' : 'border-slate-300 hover:border-indigo-400'
                      }`}
                    >
                      <span
                        className={`w-8 h-8 flex-shrink-0 rounded-full border-2 flex items-center justify-center ${
                          selected ? 'bg-indigo-600 border-indigo-600 text-white' : 'border-slate-300'
                        }`}
                        aria-hidden
                      >
                        {selected && <CheckIcon className="w-5 h-5" />}
                      </span>
                      {v.label}
                    </button>
                  );
                })}
              </div>
              <div className="space-y-3">
                {personVoices.map((v) => {
                  const isPlaying = playing === v.id;
                  return (
                    <button
                      key={v.id}
                      type="button"
                      aria-label={`${v.label} ${isPlaying ? '멈추기' : '들어 보기'}`}
                      onClick={() => togglePreview(v.id, v.url)}
                      className={`h-16 min-w-28 px-4 block rounded-2xl text-lg font-semibold border-2 ${
                        isPlaying ? 'bg-indigo-600 border-indigo-600 text-white' : 'bg-white border-slate-300 text-slate-700 hover:border-indigo-400'
                      }`}
                    >
                      {isPlaying ? '멈추기' : '들어 보기'}
                    </button>
                  );
                })}
              </div>
            </div>
            <p className="text-base text-slate-600">AI가 만든 목소리예요. 들어 보고 골라 주세요.</p>
          </div>
        )}

        {step === 2 && <TonePicker value={tone} onChange={setTone} labelledBy={HEADING_ID} />}

        {step === 3 && (
          <div className="space-y-5">
            <label className="block space-y-2">
              <span className="text-lg font-semibold text-slate-800">
                상대방 이름 <span className="text-red-600">*</span>
              </span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={personInfo?.namePlaceholder ?? '예: 손주'}
                maxLength={MAX_NAME}
                className={inputClass}
                autoFocus
              />
            </label>
            <label className="block space-y-2">
              <span className="text-lg font-semibold text-slate-800">나의 이름 (선택)</span>
              <input value={myName} onChange={(e) => setMyName(e.target.value)} placeholder="예: 할머니" maxLength={MAX_NAME} className={inputClass} />
              <span className="block text-base text-slate-600 leading-relaxed">적으면 그 이름으로 불러 드려요.</span>
            </label>
          </div>
        )}

        {error && (
          <div role="alert" className="rounded-2xl px-4 py-3 bg-red-50 border border-red-200 text-lg text-red-700">
            {error}
          </div>
        )}
      </section>

      <WizardNav showBack={step > 0} last={last} submitting={submitting} disabled={submitting} onBack={onBack} onNext={last ? onSubmit : onNext} />
    </>
  );
}

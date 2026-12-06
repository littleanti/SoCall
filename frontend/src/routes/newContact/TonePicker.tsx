// 말투 고르기 — 4가지 중 하나(LOG D34). 기본으로 만들기 ③ 단계와 내 자료로 만들기 ④ 단계가 함께 쓴다.

import { TONES, type ToneId } from '@/lib/defaults';
import { CheckIcon } from '@/components/icons';
import { onRadioKeyDown } from './shared';

export default function TonePicker({ value, onChange, labelledBy }: { value: ToneId; onChange: (id: ToneId) => void; labelledBy: string }) {
  return (
    <div role="radiogroup" aria-labelledby={labelledBy} className="space-y-3">
      {TONES.map((t, i) => {
        const selected = value === t.id;
        return (
          <button
            key={t.id}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(t.id)}
            onKeyDown={(e) => onRadioKeyDown(e, i, TONES.length, (j) => onChange(TONES[j].id))}
            className={`w-full min-h-16 flex items-center gap-3 rounded-2xl border-2 bg-white px-4 py-3 text-left transition-colors ${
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
            <span className="min-w-0">
              <span className="block text-lg font-semibold text-slate-900">{t.label}</span>
              <span className="block text-base text-slate-600">{t.description}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}

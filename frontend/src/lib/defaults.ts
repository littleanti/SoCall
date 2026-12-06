// 기본으로 바로 만들기(LOG D34) — 준비된 인물 사진·목소리와 말투 목록.
// 파일은 frontend/public/defaults/ — 사진은 AI가 만든 가상 인물(어린이 2·어른 2), 목소리는 XTTS v2 기본 화자
// (어른은 그대로, 어린이는 아이 음역으로 바꾼 것). 인물마다 목소리 2개.
// 말투 id 는 백엔드 persona.SPEECH_STYLE_PRESETS 와 같아야 한다(모르는 값은 서버가 friendly 로 받는다).

export type PersonId = 'girl' | 'boy' | 'female' | 'male';
export type VoiceId = `${PersonId}-${1 | 2}`;
export type ToneId = 'friendly' | 'cute' | 'cheerful' | 'calm';

/** character — 서버에 보내는 인물 설정(어린이 말투). 어른은 '' 이라 보내지 않는다. */
export const PEOPLE: readonly { id: PersonId; label: string; photo: string; namePlaceholder: string; character: 'girl' | 'boy' | '' }[] = [
  { id: 'girl', label: '여자아이', photo: '/defaults/girl.jpg', namePlaceholder: '예: 손녀 지우', character: 'girl' },
  { id: 'boy', label: '남자아이', photo: '/defaults/boy.jpg', namePlaceholder: '예: 손자 민준', character: 'boy' },
  { id: 'female', label: '여성', photo: '/defaults/female.jpg', namePlaceholder: '예: 딸 수진', character: '' },
  { id: 'male', label: '남성', photo: '/defaults/male.jpg', namePlaceholder: '예: 아들 준호', character: '' },
];

export const VOICES: readonly { id: VoiceId; person: PersonId; label: string; url: string }[] = PEOPLE.flatMap((p) =>
  ([1, 2] as const).map((n) => ({
    id: `${p.id}-${n}` as VoiceId,
    person: p.id,
    label: `목소리 ${n}`,
    url: `/defaults/voices/${p.id}-${n}.mp3`,
  })),
);

export const DEFAULT_TONE: ToneId = 'friendly';

export const TONES: readonly { id: ToneId; label: string; description: string }[] = [
  { id: 'friendly', label: '친근한', description: '가족처럼 다정하고 편안하게' },
  { id: 'cute', label: '애교 많은', description: '귀엽고 사랑스럽게' },
  { id: 'cheerful', label: '씩씩하고 활발한', description: '기운차고 밝게' },
  { id: 'calm', label: '차분하고 공손한', description: '천천히, 예의 바르게' },
];

/** 말투 id → 이름. 모르는 값·빈 값은 친근한. */
export function toneLabel(id: string | undefined | null): string {
  return TONES.find((t) => t.id === id)?.label ?? '친근한';
}

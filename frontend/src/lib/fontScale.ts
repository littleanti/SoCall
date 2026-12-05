// 글자 크기 3단계 (WIREFRAMES §4.7, LOG D26) — <html> font-size 를 바꾸면 rem 기반 Tailwind 전체가 함께 커진다.

export type FontScale = 'normal' | 'large' | 'xlarge';

const KEY = 'socall.fontScale';
const PERCENT: Record<FontScale, string> = { normal: '100%', large: '112.5%', xlarge: '125%' };

export const FONT_SCALES: { value: FontScale; label: string; sample: string }[] = [
  { value: 'normal', label: '보통', sample: 'text-lg' },
  { value: 'large', label: '크게', sample: 'text-xl' },
  { value: 'xlarge', label: '아주 크게', sample: 'text-2xl' },
];

export function getFontScale(): FontScale {
  try {
    const v = localStorage.getItem(KEY);
    if (v && v in PERCENT) return v as FontScale;
  } catch {
    // 저장소 접근 불가(사생활 모드 등) — 기본값
  }
  return 'normal';
}

export function applyFontScale(scale: FontScale = getFontScale()): void {
  document.documentElement.style.fontSize = PERCENT[scale];
}

export function setFontScale(scale: FontScale): void {
  try {
    localStorage.setItem(KEY, scale);
  } catch {
    // 저장 못 해도 이번 화면에는 적용한다
  }
  applyFontScale(scale);
}

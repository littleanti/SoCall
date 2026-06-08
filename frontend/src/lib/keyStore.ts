// Gemini API 키를 localStorage 에 저장/읽기/삭제하는 유틸리티 (persora settingsRepo 패턴).
// 키는 클라이언트 편의용으로 localStorage 에 보관하고, 세션 생성 시 /api/session 으로 전송한다.
// 서버는 in-memory 로만 보관한다(DR-3). TRD §5.2b 계약.

import { API_KEY_STORAGE_KEY } from '@/lib/config';

// localStorage 비활성 환경(시크릿 모드 등)을 위한 세션 메모리 폴백.
let memoryApiKey = '';

/** localStorage 에서 API 키를 읽는다. 없으면 null. */
export function getApiKey(): string | null {
  try {
    const stored = localStorage.getItem(API_KEY_STORAGE_KEY);
    if (stored) return stored;
  } catch {
    // localStorage 접근 불가 → 메모리 폴백
    if (memoryApiKey) return memoryApiKey;
  }
  return memoryApiKey || null;
}

/** API 키를 localStorage 에 저장한다. */
export function setApiKey(key: string): void {
  memoryApiKey = key;
  try {
    localStorage.setItem(API_KEY_STORAGE_KEY, key);
  } catch {
    // localStorage 비활성 환경에서는 현재 세션 메모리로만 유지한다.
  }
}

/** 저장된 API 키를 제거한다. */
export function clearApiKey(): void {
  memoryApiKey = '';
  try {
    localStorage.removeItem(API_KEY_STORAGE_KEY);
  } catch {
    // 무시
  }
}

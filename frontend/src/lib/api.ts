// REST API fetch 래퍼 (TRD §5.2 계약).
// 동일 출처(프로덕션) 또는 Vite proxy(개발)를 통해 백엔드 FastAPI 와 통신한다.

/** 응답 한 조각(문장 묶음) — 서버가 준비되는 대로 index 0,1,2… 순서로 보낸다 (LOG D30). */
export interface JobSegment {
  index: number;
  video_url: string;
  audio_url: string;
  text: string;
}

/** /api/status 응답. job 진행 상태에 따라 필드가 달라진다. */
export interface JobStatus {
  status: 'pending' | 'processing' | 'done' | 'error' | string;
  /** processing 중 단계 (LOG D24) */
  stage?: 'llm' | 'tts' | 'video' | string | null;
  /** done 이면 실제로 전달된 응답 전체(중간 실패 시 tts 단계에 보인 글보다 짧을 수 있다) */
  response_text?: string;
  /** processing: 지금까지 준비된 조각 · done: 전달된 조각 전부 (LOG D30) */
  segments?: JobSegment[];
  error?: string;
}

/** 대화 기록 메시지. */
export interface Msg {
  role: 'user' | 'assistant' | string;
  content?: string;
  text?: string;
  [key: string]: unknown;
}

/** HTTP 오류 — status 로 404(세션 없음)·409(준비 중) 등을 구분한다. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = 'ApiError';
  }
}

/** 응답 본문에 error 필드가 있으면 그것을, 없으면 상태 텍스트로 ApiError 를 던진다. */
async function jsonOrThrow<T>(resp: Response): Promise<T> {
  let data: unknown = null;
  try {
    data = await resp.json();
  } catch {
    // 본문 없음/파싱 실패
  }
  if (!resp.ok) {
    const message =
      data && typeof data === 'object' && 'error' in data && typeof (data as { error: unknown }).error === 'string'
        ? (data as { error: string }).error
        : `요청 실패 (${resp.status})`;
    throw new ApiError(message, resp.status);
  }
  return data as T;
}

/** GET /api/session/{sid} · WS session_state — 페르소나 내용·대화 원문은 미포함(DR-6/7). */
export interface SessionState {
  state: 'preparing' | 'ready' | 'error';
  persona_done: boolean;
  persona_analyzed: boolean;
  idle_done: number;
  idle_total: number;
  contact_name?: string;
  error?: string;
}

export async function getSession(sessionId: string): Promise<SessionState> {
  const resp = await fetch(`/api/session/${sessionId}`);
  return jsonOrThrow<SessionState>(resp);
}

// ── 게스트 계정 · 연락처 (TRD §13.3, LOG D26) — 게스트는 httpOnly 쿠키라 fetch 가 알아서 싣는다(same-origin) ──

export interface GuestInfo {
  created_at: number;
  contact_count: number;
}

/** 연락처 — 분석 필드·프롬프트는 서버가 싣지 않는다. 시각은 epoch 초. */
export interface Contact {
  id: string;
  name: string;
  my_name: string;
  state: 'preparing' | 'ready' | 'error';
  persona_done: boolean;
  persona_analyzed: boolean;
  /** 대화를 넣지 않았을 때의 말투 id(LOG D34) — friendly·cute·cheerful·calm */
  speech_style: string;
  /** 기본으로 만든 아이(girl·boy), 내 자료로 만들었으면 빈 문자열 (LOG D34) */
  character: string;
  idle_done: number;
  idle_total: number;
  error?: string;
  created_at: number;
  last_called_at: number | null;
  call_count: number;
}

/** 401 이면 게스트 없음 — ApiError.status 로 구분한다. */
export async function getGuest(): Promise<GuestInfo> {
  return jsonOrThrow<GuestInfo>(await fetch('/api/guest'));
}

export async function createGuest(): Promise<GuestInfo> {
  const data = await jsonOrThrow<{ guest: GuestInfo }>(await fetch('/api/guest', { method: 'POST' }));
  return data.guest;
}

/** 모든 데이터(연락처·통화) 삭제 + 쿠키 제거. */
export async function deleteGuest(): Promise<void> {
  await jsonOrThrow<unknown>(await fetch('/api/guest', { method: 'DELETE' }));
}

export async function listContacts(): Promise<Contact[]> {
  const data = await jsonOrThrow<{ contacts: Contact[] }>(await fetch('/api/contacts'));
  return data.contacts;
}

export async function getContact(contactId: string): Promise<Contact> {
  const data = await jsonOrThrow<{ contact: Contact }>(await fetch(`/api/contacts/${contactId}`));
  return data.contact;
}

/**
 * 연락처 만들기: photo, audio, chat_history(선택), name, my_name(선택)을 multipart 로 POST.
 * 주의: Content-Type 을 수동 지정하지 않는다(브라우저가 multipart boundary 를 설정).
 */
export async function createContact(form: FormData): Promise<Contact> {
  const data = await jsonOrThrow<{ contact: Contact }>(await fetch('/api/contacts', { method: 'POST', body: form }));
  return data.contact;
}

export async function deleteContact(contactId: string): Promise<void> {
  await jsonOrThrow<unknown>(await fetch(`/api/contacts/${contactId}`, { method: 'DELETE' }));
}

/** 연락처에 건다 → 통화 세션. 준비된 연락처면 state='ready' 로 바로 돌아온다. */
export async function callContact(contactId: string): Promise<{ session_id: string; state: SessionState['state'] }> {
  return jsonOrThrow(await fetch(`/api/contacts/${contactId}/call`, { method: 'POST' }));
}

export const contactPhotoUrl = (contactId: string) => `/api/contacts/${contactId}/photo`;

/**
 * 통화 끊기 — 서버가 진행 중인 응답 생성을 멈춘다(멱등, LOG D30 리뷰). 보내고 잊는다:
 * 화면을 떠나도 요청이 살아남게 keepalive, 오류(404 등)는 무시 — 통화를 나가는 것을 막지 않는다.
 */
export function endCall(sessionId: string): void {
  try {
    void fetch(`/api/session/${sessionId}/end`, { method: 'POST', keepalive: true }).catch(() => {});
  } catch {
    // fetch 자체가 던지는 경우(keepalive 미지원 등)도 무시
  }
}

/** 사용자 메시지 제출 → 백그라운드 파이프라인 시작 (Phase 3 에서 사용). */
export async function sendMessage(sessionId: string, text: string): Promise<{ job_id: string }> {
  const resp = await fetch('/api/message', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, text }),
  });
  return jsonOrThrow<{ job_id: string }>(resp);
}

/** 작업 상태 폴링 (Phase 3 에서 사용). */
export async function getStatus(sessionId: string, jobId: string): Promise<JobStatus> {
  const resp = await fetch(`/api/status/${sessionId}/${jobId}`);
  return jsonOrThrow<JobStatus>(resp);
}

/** idle 영상 URL 목록 (Phase 3 에서 사용). */
export async function getIdle(sessionId: string): Promise<{ idle_videos: string[] }> {
  const resp = await fetch(`/api/idle/${sessionId}`);
  return jsonOrThrow<{ idle_videos: string[] }>(resp);
}

/** 대화 기록 (Phase 3 에서 사용). */
export async function getHistory(sessionId: string): Promise<{ messages: Msg[] }> {
  const resp = await fetch(`/api/history/${sessionId}`);
  return jsonOrThrow<{ messages: Msg[] }>(resp);
}

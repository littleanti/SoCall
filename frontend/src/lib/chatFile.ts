// 카카오톡 대화 파일(.txt) / 평문 대화 파서 — 페르소나 분석 입력 정규화.
// persora src/lib/chatFile.ts 이식. 대화 파일은 클 수 있으므로 말미(tail)만 잘라
// 페르소나 분석에 쓴다(최근 대화일수록 현재 말투/관계를 잘 반영).
// 서버(backend/persona.py:parse_kakao_chat_tail)와 동일 로직·동일 상한을 유지한다(TRD §12).

/** 분석 입력 상한(문자). ★ 서버 PERSONA_ANALYSIS_MAX_CHARS(6000)와 반드시 일치(단일 출처). */
export const MAX_CHAT_CHARS = 6000;

/**
 * 카카오톡 export 머리말로 보이는 선두 메타 줄 패턴.
 * 매칭되는 동안 선두 줄을 한 줄씩 떼어낸다. 매칭 안 되면 멈춰 원문을 보존한다(평문 샘플 안전).
 */
function isKakaoHeaderLine(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed) return true; // 머리말 사이의 빈 줄은 함께 흡수
  if (/님과의?\s*(카카오톡\s*)?대화$/.test(trimmed)) return true; // 실제 export: "OOO 님과 카카오톡 대화"
  if (/^저장한 날짜\s*:/.test(trimmed)) return true;
  if (/^Date Saved\s*:/i.test(trimmed)) return true;
  // 날짜 구분선: 양끝 하이픈으로 감싼 "YYYY년 M월 D일 ..." 형태
  if (/^-{3,}.*\d{4}년.*-{3,}$/.test(trimmed)) return true;
  return false;
}

/**
 * 카카오톡 export(.txt) 또는 평문 라인-단위 대화를 받아 말미(tail)만 잘라 반환한다.
 *  1. CRLF/CR → LF 정규화.
 *  2. 선두 export 머리말 줄 제거(매칭 안 되면 원문 유지 — 평문 샘플도 통과).
 *  3. 말미에서 maxChars 자만 취하되, 줄 중간 절단을 피해 첫 줄바꿈 이후부터 시작.
 *  4. 앞뒤 공백 trim 후 반환. 화자 라벨/타임스탬프는 보존한다.
 */
export function parseKakaoChatTail(rawText: string, maxChars: number = MAX_CHAT_CHARS): string {
  if (!rawText) return '';

  // 1) 줄바꿈 정규화
  const normalized = rawText.replace(/\r\n?/g, '\n');

  // 2) 선두 머리말 제거 — 머리말이 아닌 첫 줄을 만날 때까지만 떼어낸다.
  const lines = normalized.split('\n');
  let start = 0;
  while (start < lines.length && isKakaoHeaderLine(lines[start])) {
    start += 1;
  }
  // 모든 줄이 머리말처럼 보이면 원문을 그대로 둔다(헤더만 있는 파일 안전).
  const body = start >= lines.length ? normalized : lines.slice(start).join('\n');

  // 3) 말미 maxChars 컷
  if (body.length <= maxChars) {
    return body.trim();
  }
  let tail = body.slice(body.length - maxChars);
  // 줄 중간에서 끊겼다면 첫 줄바꿈 이후부터 시작해 부분 줄을 버린다.
  const firstBreak = tail.indexOf('\n');
  if (firstBreak >= 0) {
    tail = tail.slice(firstBreak + 1);
  }

  // 4) trim
  return tail.trim();
}

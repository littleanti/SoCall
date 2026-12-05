// 통화 자막 — 마지막 대화만, 화면 위쪽(이름·상태 아래) 반투명 상자에 (LOG D28, WIREFRAMES §4.6).
// 위에 두는 이유: 세로 사진을 화면 높이에 맞추면 입이 아래쪽에 와서 아래 자막은 입을 가린다(FaceTime Live Captions도 위).
//
// - 대화 자막: 내 말 1줄(흐리게) + 상대 응답 최대 3줄. 다음 턴이 시작될 때까지 남는다(자동으로 사라지지 않음).
//   응답을 누르면 대화 기록이 열린다(3줄에서 잘린 뒷부분을 보려고).
// - 말하는 동안(음성 모드)은 인식 중인 내 말이 대화 자막 자리를 대신한다. 응답을 기다리는 동안은 3-dot.
// - 자막을 꺼도(showConversation=false) 인식 중 텍스트·마이크 안내·"다시 보내기"는 보인다 — 내가 할 일이라서.
// - 낮은 화면(높이 560px 이하 — 가로 휴대폰·작은 휴대폰·키보드)은 숨기지 않고 줄인다: 응답 1줄, 내 말 줄은 생략(실패면 유지).
// - 보일 것이 없으면 아무것도 그리지 않는다(얼굴을 다 보이게).

import type { ChatMessage } from '@/components/ChatLog';

const SHORT_HIDE = '[@media(max-height:560px)]:hidden';

/** 마지막 대화 — 끝이 응답이면 그 앞의 내 말과 함께, 끝이 내 말이면 내 말만. */
export function lastExchange(messages: ChatMessage[]): { mine?: ChatMessage; reply?: ChatMessage } {
  const last = messages[messages.length - 1];
  if (!last) return {};
  if (last.role === 'user') return { mine: last };
  const prev = messages[messages.length - 2];
  return { mine: prev?.role === 'user' ? prev : undefined, reply: last };
}

export default function CallCaptions({
  messages,
  showConversation,
  interimText,
  hint,
  listening,
  muted,
  waiting,
  onRetry,
  retryDisabled,
  onOpenHistory,
}: {
  messages: ChatMessage[];
  showConversation: boolean;
  interimText: string;
  hint: string | null;
  /** 음성 모드에서 듣는 중 — 말이 없을 때 "말씀하시면 자동으로 전달돼요"를 보인다 */
  listening: boolean;
  /** 음성 모드에서 음소거 중 — 다시 켜는 법을 안내한다(LOG D29) */
  muted: boolean;
  waiting: boolean;
  onRetry: (id: number) => void;
  retryDisabled: boolean;
  onOpenHistory: () => void;
}) {
  const { mine, reply } = lastExchange(messages);
  const failed = mine?.failed ? mine : undefined;
  const speaking = interimText.trim() !== '';
  const showMine = !speaking && !!mine && (showConversation || !!failed);
  const showReply = !speaking && showConversation && !!reply;
  // 응답 글이 먼저 와도 자막이 꺼져 있으면 기다림 표시는 영상이 나올 때까지 남긴다(리뷰 D28)
  const showDots = !speaking && waiting && !showReply;
  const idleHint =
    hint || speaking ? null : muted ? '음소거를 다시 누르면 들어요' : listening ? '말씀하시면 자동으로 전달돼요' : null;

  if (!speaking && !showMine && !showReply && !showDots && !hint && !idleHint) return null;

  return (
    <div className="mx-4 flex flex-col gap-1.5 rounded-2xl bg-black/60 backdrop-blur-sm px-4 py-3 text-white">
      {speaking && (
        <p className="text-lg leading-snug line-clamp-3 [@media(max-height:560px)]:line-clamp-2 break-words">
          <span className="font-semibold text-white/70">나 </span>
          {interimText}
        </p>
      )}
      {showMine && mine && (
        <p
          className={`text-base leading-snug line-clamp-1 break-words ${
            failed ? 'text-red-200' : `text-white/75 ${SHORT_HIDE}`
          }`}
        >
          <span className="font-semibold">나 </span>
          {mine.text}
        </p>
      )}
      {failed && !speaking && (
        <button
          type="button"
          onClick={() => onRetry(failed.id)}
          disabled={retryDisabled}
          className="self-start min-h-11 px-4 rounded-full bg-white text-base font-semibold text-red-600 disabled:opacity-50"
        >
          ↻ 다시 보내기
        </button>
      )}
      {showReply && reply && (
        <button
          type="button"
          onClick={onOpenHistory}
          aria-haspopup="dialog"
          className="text-left text-lg leading-snug line-clamp-3 [@media(max-height:560px)]:line-clamp-1 break-words"
        >
          {reply.text}
        </button>
      )}
      {showDots && (
        <div className="flex gap-1.5 py-1.5" aria-hidden="true">
          <span className="w-2.5 h-2.5 rounded-full bg-white/90 animate-bounce [animation-delay:-0.3s]" />
          <span className="w-2.5 h-2.5 rounded-full bg-white/90 animate-bounce [animation-delay:-0.15s]" />
          <span className="w-2.5 h-2.5 rounded-full bg-white/90 animate-bounce" />
        </div>
      )}
      {hint && <p className="text-base text-amber-300">{hint}</p>}
      {idleHint && <p className={`text-base text-white/70 ${SHORT_HIDE}`}>{idleHint}</p>}
    </div>
  );
}

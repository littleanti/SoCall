// 설정/업로드 화면 (upload.html 이식). WIREFRAMES §2 / §6(Phase 7).
// photo + audio + 대화 상대(name/my_name) + chat_history(붙여넣기/.txt 첨부)
// → FormData multipart POST /api/session → /call/:id.

import { useRef, useState, useEffect, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { createSession } from '@/lib/api';
import { parseKakaoChatTail, MAX_CHAT_CHARS } from '@/lib/chatFile';
import { useToast } from '@/components/Toast';

// 서버 한도(backend/config.py MAX_PHOTO_BYTES·MAX_AUDIO_BYTES)와 같게 — 업로드 전에 미리 알린다(LOG D24).
const MAX_PHOTO_MB = 15;
const MAX_AUDIO_MB = 30;
const tooBig = (file: File, mb: number) => file.size > mb * 1024 * 1024;

export default function SetupPage() {
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const [photo, setPhoto] = useState<File | null>(null);
  const [photoPreview, setPhotoPreview] = useState<string>('');
  const [audio, setAudio] = useState<File | null>(null);
  const [audioPreview, setAudioPreview] = useState<string>('');   // objectURL — revoke on replace/unmount
  const audioPreviewRef = useRef<string>('');  // ref mirrors audioPreview for stale-closure-safe cleanup
  const [name, setName] = useState('');        // 상대방(아바타) 이름 — 필수
  const [myName, setMyName] = useState('');     // 나의 이름 — 선택
  const [chatHistory, setChatHistory] = useState('');
  const [chatFileName, setChatFileName] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const chatFileInputRef = useRef<HTMLInputElement>(null);
  const audioInputRef = useRef<HTMLInputElement>(null);

  // 사진 선택 → FileReader 미리보기 (upload.html 이식).
  const onPhotoChange = (file: File | null) => {
    setPhoto(file);
    if (!file) {
      setPhotoPreview('');
      return;
    }
    const reader = new FileReader();
    reader.onload = (ev) => setPhotoPreview((ev.target?.result as string) ?? '');
    reader.readAsDataURL(file);
  };

  // 오디오 선택 → objectURL 생성 미리보기. 이전 URL은 revoke 후 교체 (메모리 누수 방지).
  // Side effects (revoke/create) are kept outside the setState updater so React Strict Mode
  // double-invocation does not leak an objectURL.
  const onAudioChange = (file: File | null) => {
    setAudio(file);
    if (audioPreviewRef.current) URL.revokeObjectURL(audioPreviewRef.current);
    const newUrl = file ? URL.createObjectURL(file) : '';
    audioPreviewRef.current = newUrl;
    setAudioPreview(newUrl);
    // 같은 파일 재첨부 허용 (onChange 재발화)
    if (audioInputRef.current) audioInputRef.current.value = '';
  };

  // 언마운트 시 audioPreview objectURL 해제 (photo는 dataURL이므로 불필요).
  // Reads audioPreviewRef (not state) so the cleanup is never stale.
  useEffect(() => {
    return () => {
      if (audioPreviewRef.current) URL.revokeObjectURL(audioPreviewRef.current);
    };
  }, []);

  // .txt 대화 파일 첨부 → utf-8 텍스트 읽기 → 머리말 정리/말미 컷 → textarea 채움(이후 편집 가능).
  const onChatFileChange = (file: File | null) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const raw = (ev.target?.result as string) ?? '';
      setChatHistory(parseKakaoChatTail(raw, MAX_CHAT_CHARS));
      setChatFileName(file.name);
    };
    reader.onerror = () => {
      pushToast('대화 파일을 읽지 못했습니다. 다른 파일을 시도해 주세요.', 'error');
    };
    reader.readAsText(file, 'utf-8');
    // 같은 파일 재첨부 허용 (onChange 재발화)
    if (chatFileInputRef.current) chatFileInputRef.current.value = '';
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');

    if (!photo) {
      setError('인물 사진을 선택해 주세요.');
      return;
    }
    if (!audio) {
      setError('목소리 샘플을 선택해 주세요.');
      return;
    }
    if (tooBig(photo, MAX_PHOTO_MB)) {
      setError(`사진이 너무 커요. ${MAX_PHOTO_MB}MB 이하로 골라 주세요.`);
      return;
    }
    if (tooBig(audio, MAX_AUDIO_MB)) {
      setError(`목소리 파일이 너무 커요. ${MAX_AUDIO_MB}MB 이하로 골라 주세요.`);
      return;
    }
    if (!name.trim()) {
      setError('상대방 이름을 입력해 주세요.');
      return;
    }
    if (!chatHistory.trim()) {
      setError('대화 내역을 입력하거나 파일을 첨부해 주세요.');
      return;
    }

    setLoading(true);
    try {
      const fd = new FormData();
      fd.append('photo', photo);
      fd.append('audio', audio);
      // 제출 시 1회 정규화(붙여넣은 머리말 정리·말미 컷). 첨부 경로는 이미 파싱돼 no-op.
      fd.append('chat_history', parseKakaoChatTail(chatHistory, MAX_CHAT_CHARS));
      fd.append('name', name.trim());
      const trimmedMyName = myName.trim();
      if (trimmedMyName) fd.append('my_name', trimmedMyName);

      const { session_id } = await createSession(fd);
      navigate(`/call/${session_id}`);
    } catch (err) {
      const msg = err instanceof Error && err.message ? err.message : '세션 생성에 실패했습니다.';
      setError(msg);
      pushToast(msg, 'error');
      setLoading(false);
    }
  };

  return (
    <section className="max-w-lg mx-auto px-4 py-6 space-y-5">
      <div>
        <h1 className="text-xl font-bold text-slate-900">SoCall</h1>
        <p className="text-sm text-slate-500 mt-1">AI 말벗 도우미 서비스</p>
      </div>

      <form onSubmit={onSubmit} className="space-y-5">
        {/* 인물 사진 */}
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-soft-sm space-y-3">
          <span className="block text-xs font-semibold uppercase tracking-wide text-slate-400">인물 사진</span>
          <label className="flex flex-col items-center justify-center gap-2 min-h-28 rounded-2xl border-2 border-dashed border-slate-200 bg-slate-50 text-slate-400 text-sm font-medium cursor-pointer hover:border-indigo-300 hover:text-indigo-500 transition-colors overflow-hidden">
            <input
              type="file"
              accept="image/jpeg,image/png"
              hidden
              onChange={(e) => onPhotoChange(e.target.files?.[0] ?? null)}
            />
            {photoPreview ? (
              <img src={photoPreview} alt="미리보기" className="max-h-40 w-full object-contain" />
            ) : (
              <span>사진 선택 (JPEG / PNG)</span>
            )}
          </label>
          <p className="text-xs text-slate-500">정면을 바라보는 얼굴이 크게 나온, 밝은 곳에서 찍은 사진이 가장 자연스러워요.</p>
          {photo && (
            <p className="text-xs text-slate-500 truncate">
              <span aria-hidden>📎</span> {photo.name}
            </p>
          )}
        </div>

        {/* 목소리 샘플 */}
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-soft-sm space-y-3">
          <span className="block text-xs font-semibold uppercase tracking-wide text-slate-400">목소리 샘플 (wav/mp3)</span>
          <label className="flex items-center justify-center gap-2 min-h-12 rounded-xl border-2 border-dashed border-slate-200 bg-slate-50 text-slate-400 text-sm font-medium cursor-pointer hover:border-indigo-300 hover:text-indigo-500 transition-colors px-3">
            <input
              ref={audioInputRef}
              type="file"
              accept="audio/wav,audio/mp3,audio/mpeg"
              hidden
              onChange={(e) => onAudioChange(e.target.files?.[0] ?? null)}
            />
            <span className="truncate">오디오 파일 선택</span>
          </label>
          <p className="text-xs text-slate-500">조용한 곳에서 그분 혼자 10초 이상 말씀하신 녹음이 목소리를 가장 잘 살려요.</p>
          {audio && audioPreview && (
            <>
              <p className="text-xs text-slate-500 truncate">
                <span aria-hidden>📎</span> {audio.name}
              </p>
              <audio controls src={audioPreview} className="w-full" />
            </>
          )}
        </div>

        {/* 대화 상대 (이름 2단) */}
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-soft-sm space-y-3">
          <span className="block text-xs font-semibold uppercase tracking-wide text-slate-400">대화 상대</span>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-xs font-medium text-slate-500">
                상대방 이름 <span className="text-red-500">*</span>
              </span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="예: 손주"
                className="w-full bg-slate-50 border-[1.5px] border-slate-200 rounded-xl px-3 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-indigo-500 focus:bg-white transition-colors"
              />
            </label>
            <label className="space-y-1">
              <span className="text-xs font-medium text-slate-500">나의 이름 (선택)</span>
              <input
                value={myName}
                onChange={(e) => setMyName(e.target.value)}
                placeholder="예: 할머니"
                className="w-full bg-slate-50 border-[1.5px] border-slate-200 rounded-xl px-3 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-indigo-500 focus:bg-white transition-colors"
              />
            </label>
          </div>
          <p className="text-xs text-slate-400 leading-relaxed">
            상대방은 아바타가 흉내 낼 인물입니다. 나의 이름을 넣으면 대화에서 화자를 구분하고,
            아바타가 당신을 그 이름으로 부릅니다.
          </p>
        </div>

        {/* 대화 내역 (붙여넣기 + .txt 첨부) */}
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-soft-sm space-y-2">
          <div className="flex items-center justify-between">
            <span className="block text-xs font-semibold uppercase tracking-wide text-slate-400">대화 내역</span>
            <label className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-500 cursor-pointer">
              <input
                ref={chatFileInputRef}
                type="file"
                accept=".txt,text/plain"
                hidden
                onChange={(e) => onChatFileChange(e.target.files?.[0] ?? null)}
              />
              <span aria-hidden>📎</span>
              <span>.txt 첨부</span>
            </label>
          </div>
          <textarea
            value={chatHistory}
            onChange={(e) => {
              setChatHistory(e.target.value);
              if (chatFileName) setChatFileName('');
            }}
            rows={6}
            placeholder="카카오톡 대화 .txt 를 첨부하거나 대화 내용을 붙여넣어 주세요."
            className="w-full bg-slate-50 border-[1.5px] border-slate-200 rounded-xl px-4 py-3 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-indigo-500 focus:bg-white transition-all resize-none leading-relaxed"
          />
          {(chatFileName || chatHistory) && (
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span className="truncate">{chatFileName ? `📎 ${chatFileName}` : ''}</span>
              <span className="flex-shrink-0">{chatHistory.length.toLocaleString()}자</span>
            </div>
          )}
        </div>

        {/* 데이터 전송 고지 (DR-1) — 답변은 서버가 Google Gemini 로 생성한다 */}
        <p className="rounded-xl px-4 py-3 bg-amber-50 border border-amber-200 text-xs text-amber-700 leading-relaxed">
          대화 내역과 통화 중 메시지는 답변을 만들기 위해 Google Gemini로 전송돼요. 사진·목소리는 이 서버에서만 처리되고,
          통화가 끝나고 1시간이 지나면 지워져요.
        </p>

        <button
          type="submit"
          disabled={loading}
          className="w-full py-3.5 rounded-2xl bg-socall-gradient text-white font-semibold text-sm shadow-glow hover:opacity-90 active:scale-[.98] disabled:opacity-50 disabled:active:scale-100 transition-all"
        >
          {loading ? '파일을 올리는 중...' : '통화 시작'}
        </button>

        {error && (
          <div className="rounded-xl px-4 py-3 bg-red-50 border border-red-200 text-sm text-red-600">{error}</div>
        )}
      </form>
    </section>
  );
}

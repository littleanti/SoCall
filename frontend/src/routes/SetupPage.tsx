// 설정/업로드 화면 (upload.html 이식). WIREFRAMES §2.
// photo + audio + chat_history + KeyInput → FormData multipart POST /api/session → /call/:id.

import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import KeyInput from '@/components/KeyInput';
import { createSession } from '@/lib/api';
import { getApiKey } from '@/lib/keyStore';
import { useToast } from '@/components/Toast';

export default function SetupPage() {
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const [photo, setPhoto] = useState<File | null>(null);
  const [photoPreview, setPhotoPreview] = useState<string>('');
  const [audio, setAudio] = useState<File | null>(null);
  const [chatHistory, setChatHistory] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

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
    if (!chatHistory.trim()) {
      setError('대화 내역을 입력해 주세요.');
      return;
    }

    setLoading(true);
    try {
      const fd = new FormData();
      fd.append('photo', photo);
      fd.append('audio', audio);
      fd.append('chat_history', chatHistory);
      // 키는 keyStore 단일 출처에서 가져온다(KeyInput 이 저장).
      const apiKey = getApiKey();
      if (apiKey) fd.append('api_key', apiKey);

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
          {photo && <p className="text-xs text-slate-500 truncate">{photo.name}</p>}
        </div>

        {/* 목소리 샘플 */}
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-soft-sm space-y-3">
          <span className="block text-xs font-semibold uppercase tracking-wide text-slate-400">목소리 샘플 (wav/mp3)</span>
          <label className="flex items-center justify-center gap-2 min-h-12 rounded-xl border-2 border-dashed border-slate-200 bg-slate-50 text-slate-400 text-sm font-medium cursor-pointer hover:border-indigo-300 hover:text-indigo-500 transition-colors px-3">
            <input
              type="file"
              accept="audio/wav,audio/mp3,audio/mpeg"
              hidden
              onChange={(e) => setAudio(e.target.files?.[0] ?? null)}
            />
            <span className="truncate">{audio ? audio.name : '오디오 파일 선택'}</span>
          </label>
        </div>

        {/* 대화 내역 */}
        <div className="rounded-2xl bg-white border border-slate-200 p-4 shadow-soft-sm space-y-2">
          <span className="block text-xs font-semibold uppercase tracking-wide text-slate-400">대화 내역</span>
          <textarea
            value={chatHistory}
            onChange={(e) => setChatHistory(e.target.value)}
            rows={6}
            placeholder="카카오톡 대화 내보내기 등..."
            className="w-full bg-slate-50 border-[1.5px] border-slate-200 rounded-xl px-4 py-3 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-indigo-500 focus:bg-white transition-all resize-none leading-relaxed"
          />
        </div>

        {/* Gemini 키 (선택) */}
        <KeyInput />

        <button
          type="submit"
          disabled={loading}
          className="w-full py-3.5 rounded-2xl bg-socall-gradient text-white font-semibold text-sm shadow-glow hover:opacity-90 active:scale-[.98] disabled:opacity-50 disabled:active:scale-100 transition-all"
        >
          {loading ? '준비 중... (idle 영상 생성)' : '통화 시작'}
        </button>

        {error && (
          <div className="rounded-xl px-4 py-3 bg-red-50 border border-red-200 text-sm text-red-600">{error}</div>
        )}
      </form>
    </section>
  );
}

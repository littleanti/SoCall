// 연락처 사진 원형 — 사진을 못 불러오면 이름 첫 글자 (WIREFRAMES §5).

import { useState } from 'react';
import { contactPhotoUrl } from '@/lib/api';

interface Props {
  contactId: string;
  name: string;
  size?: number;
  className?: string;
}

export default function ContactAvatar({ contactId, name, size = 64, className = '' }: Props) {
  const [failed, setFailed] = useState(false);
  const style = { width: size, height: size };
  if (failed) {
    return (
      <div
        style={{ ...style, fontSize: size * 0.42 }}
        className={`flex-shrink-0 rounded-full bg-indigo-100 text-indigo-700 font-bold flex items-center justify-center ${className}`}
        aria-hidden
      >
        {name.trim().charAt(0) || '?'}
      </div>
    );
  }
  return (
    <img
      src={contactPhotoUrl(contactId)}
      alt=""
      style={style}
      className={`flex-shrink-0 rounded-full object-cover bg-slate-200 ${className}`}
      onError={() => setFailed(true)}
    />
  );
}

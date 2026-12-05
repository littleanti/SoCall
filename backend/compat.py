"""
PyTorch 2.11+ 호환 패치 (TRD §2) — TTS 0.22 · SadTalker 를 import 하기 **전에** apply() 한다.

- torch.load: TTS 0.22 체크포인트는 weights_only=True(2.6+ 기본값)로 열리지 않는다 → False 강제.
- torchaudio.load: 2.11+ 는 torchcodec 이 없으면 실패한다 → soundfile 로 대체.

torch 를 import 하는 비용이 커서 모듈 import 시점이 아니라 첫 모델 로딩 때 적용한다(LOG D23).
"""

import threading

_applied = False
_lock = threading.Lock()


def apply() -> None:
    """패치를 한 번만 적용한다(스레드 안전, 여러 번 불러도 됨)."""
    global _applied
    with _lock:
        if _applied:
            return
        import soundfile as sf
        import torch
        import torchaudio

        orig_load = torch.load

        def _torch_load(*args, **kwargs):
            kwargs["weights_only"] = False
            return orig_load(*args, **kwargs)

        def _torchaudio_load(uri, frame_offset=0, num_frames=-1, normalize=True,
                             channels_first=True, format=None, buffer_size=4096, backend=None):
            data, sr = sf.read(uri, start=frame_offset,
                               stop=frame_offset + num_frames if num_frames > 0 else None,
                               dtype="float32", always_2d=True)
            tensor = torch.from_numpy(data.T) if channels_first else torch.from_numpy(data)
            return tensor, sr

        torch.load = _torch_load
        torchaudio.load = _torchaudio_load
        _applied = True

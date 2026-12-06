"""기본 목소리 만들기 (LOG D34) — frontend/public/defaults/voices/*.mp3 (어린이 4 · 어른 4)를 다시 만든다.

방법: XTTS v2 모델의 **내장 화자**로 한국어 문장을 읽게 한다(모델을 이미 받아 둔 환경이면 새로 내려받는 것이 없다 —
처음이면 TTS 라이브러리가 모델을 내려받는다).
어른 목소리(여성·남성)는 그대로 쓰고, 어린이 목소리는 ffmpeg 로 다시 표본화해 음높이와 포먼트를
같은 비율로 올려 어린이 음역으로 옮긴다(asetrate → aresample → atempo: 높이만 올리고 말 빠르기는 그대로).
남자아이 목소리도 여성 화자에서 만든다 — 변성기 전 남자아이는 음역이 여자아이와 비슷하고,
성인 남성 화자를 그만큼 올리면 부자연스럽다.

이 파일들은 (1) 기본 경로의 미리듣기, (2) 연락처의 목소리 샘플(`audio`)로 그대로 올라간다.
사람이 만든 녹음이 아니라 합성 음성을 변조한 것이며, 모델 라이선스(Coqui Public Model License)를 따른다.

XTTS 는 가끔 문장을 빠뜨리거나 늘어뜨린다. 듣지 않고도 걸러내려고 문장을 덩어리(두 문장)씩 합성해
말 빠르기(음절/초)가 사람 말 범위를 벗어나면 시드를 바꿔 다시 만든다. 발음이 맞는지까지는 잡지 못한다 —
빠르기는 멀쩡한데 한 덩어리가 뭉개진 일이 실제로 있었다(지금은 표에서 뺀 Ana Florence 화자 등). 새로 만들면 들어 보거나
받아쓰기로 확인한다.

검사를 통과한 목소리만 mp3 를 바꿔 쓴다 — 범위를 벗어나면 있던 파일을 그대로 두고 끝낸다(종료 코드 1).

사용(저장소 루트에서):
    .venv/Scripts/python.exe scripts/make_default_voices.py            # 8개 만들고 수치 확인
    .venv/Scripts/python.exe scripts/make_default_voices.py --clone    # + 통화 경로(복제 합성)의 음높이도 확인
    .venv/Scripts/python.exe scripts/make_default_voices.py --device cpu   # 서버가 GPU 를 쓰는 중일 때
    .venv/Scripts/python.exe scripts/make_default_voices.py --only female-2   # 하나만 다시

같은 장치에서는 시드가 같아 결과가 거의 같지만, CPU 와 GPU 사이에는 표본이 조금 다를 수 있다.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "frontend" / "public" / "defaults" / "voices"

# 미리듣기로도 들리는 문장 — 같은 또래의 목소리는 같은 문장을 읽어 서로 견주기 쉽다.
# 두 문장씩 한 덩어리로 합성한다: XTTS 는 아주 짧은 문장(10음절 안팎)을 늘어뜨리거나 뒤에 군소리를 붙이는 일이 잦다.
SENTENCES = {
    "child": (
        "안녕하세요! 오늘 학교에서 친구들이랑 재미있게 놀았어요. 점심도 맛있게 먹었고요.",
        "집에 와서는 숙제도 다 했어요. 이따가 재미있는 이야기 많이 해 드릴게요.",
    ),
    "adult": (
        "안녕하세요. 오늘은 날씨가 참 좋네요. 점심은 맛있게 드셨어요?",
        "저는 요즘 잘 지내고 있어요. 주말에는 가까운 곳으로 산책도 다녀왔어요.",
        "다음에는 우리 같이 가요. 이따가 재미있는 이야기 많이 나눠요.",
    ),
}
CLONE_TEXT = {
    "child": "할머니, 오늘은 뭐 하셨어요? 저는 숙제 다 하고 놀았어요.",
    "adult": "오늘은 뭐 하셨어요? 저는 일 마치고 집에 왔어요.",
}
GAP_S = 0.35          # 문장 사이 쉼
MAX_TRIES = 6         # 한 덩어리를 다시 만드는 횟수

# id · 음역 갈래 · 내장 화자 · 올림 비율(음높이·포먼트 공통, 1.0 = 그대로) · 시드
VOICES = (
    {"id": "girl-1", "kind": "child", "speaker": "Daisy Studious", "shift": 1.15, "seed": 11},
    {"id": "girl-2", "kind": "child", "speaker": "Brenda Stern", "shift": 1.24, "seed": 12},
    {"id": "boy-1", "kind": "child", "speaker": "Gracie Wise", "shift": 1.22, "seed": 13},
    {"id": "boy-2", "kind": "child", "speaker": "Gitta Nikolina", "shift": 1.18, "seed": 14},
    {"id": "female-1", "kind": "female", "speaker": "Annmarie Nele", "shift": 1.0, "seed": 21},
    {"id": "female-2", "kind": "female", "speaker": "Sofia Hellen", "shift": 1.0, "seed": 25},
    {"id": "male-1", "kind": "male", "speaker": "Royston Min", "shift": 1.0, "seed": 23},
    {"id": "male-2", "kind": "male", "speaker": "Damien Black", "shift": 1.0, "seed": 24},
)

# 받아들이는 중앙 음높이(Hz) — 초등 저학년 어린이 대략 230~300, 성인 여성 150~250, 성인 남성 85~155.
# 어린이 하한은 조금 낮춰 225 로 둔다(남자아이 목소리가 230 안팎이라 측정 오차로 떨어지지 않게).
F0_RANGE = {"child": (225.0, 330.0), "female": (135.0, 260.0), "male": (75.0, 165.0)}
CLONE_MARGIN = 15.0   # 복제 합성은 조금 낮아지거나 높아질 수 있어 여유를 둔다
DUR_MIN, DUR_MAX = 10.0, 25.0
VOICED_MIN = 5.0
RATE_MIN, RATE_MAX = 3.5, 7.0   # 음절/초 — 이 밖이면 빠뜨렸거나 늘어진 것으로 본다


def syllables(text: str) -> int:
    """한글 음절 수."""
    return sum(1 for ch in text if "가" <= ch <= "힣")


def median_f0(path: str) -> tuple[float, float, float]:
    """파일의 유성 구간 기본 주파수 — (중앙값, 10%, 90%) Hz."""
    import librosa
    import numpy as np

    y, sr = librosa.load(path, sr=22050, mono=True)
    f0, voiced, _ = librosa.pyin(y, fmin=60, fmax=600, sr=sr, frame_length=2048)
    f = f0[voiced & ~np.isnan(f0)]
    if len(f) == 0:
        return 0.0, 0.0, 0.0
    return float(np.median(f)), float(np.percentile(f, 10)), float(np.percentile(f, 90))


def shift_to_mp3(ffmpeg: str, src_wav: str, dst_mp3: str, sr: int, factor: float) -> None:
    """다시 표본화로 음높이·포먼트를 factor 배 올리고(빠르기는 되돌림, 1.0 이면 그대로) 음량을 맞춰 모노 mp3 로 쓴다."""
    shift = f"asetrate={round(sr * factor)},aresample=44100,atempo={1 / factor:.6f}," if factor != 1.0 else ""
    chain = shift + "loudnorm=I=-18:TP=-2:LRA=11"
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src_wav, "-af", chain,
           "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "128k", dst_mp3]
    done = subprocess.run(cmd, capture_output=True)
    if done.returncode != 0:
        raise SystemExit("ffmpeg 실패: " + done.stderr.decode("utf-8", "replace")[-400:])


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="기본 목소리(mp3) 만들기")
    ap.add_argument("--device", choices=("auto", "cpu"), default="auto", help="cpu 면 GPU 를 쓰지 않는다")
    ap.add_argument("--out", default=str(OUT_DIR), help="mp3 를 쓸 폴더")
    ap.add_argument("--clone", action="store_true", help="각 목소리로 복제 합성한 결과의 음높이도 잰다")
    ap.add_argument("--only", nargs="+", metavar="ID", help="이 id 만 다시 만든다(예: --only female-2)")
    args = ap.parse_args()
    unknown = sorted(set(args.only or ()) - {v["id"] for v in VOICES})
    if unknown:
        ap.error("모르는 id: " + ", ".join(unknown))
    if args.device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = ""

    sys.path.insert(0, str(ROOT / "backend"))
    import librosa
    import numpy as np
    import soundfile as sf
    import torch

    import tts as tts_mod
    from media import get_ffmpeg_exe, prepare_reference_audio

    api = tts_mod.get_tts_model()
    if api is None:
        raise SystemExit("Coqui TTS 를 불러오지 못했어요.")
    model = api.synthesizer.tts_model
    sr = model.config.audio.output_sample_rate
    speakers = model.speaker_manager.speakers
    ffmpeg = get_ffmpeg_exe()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    def say(lat: dict, sentence: str, seed: int) -> tuple[np.ndarray, float, int]:
        """한 덩어리를 말 빠르기가 범위 안에 들 때까지 만든다 — (파형, 음절/초, 쓴 횟수)."""
        rate = 0.0
        for attempt in range(MAX_TRIES):
            torch.manual_seed(seed + 1000 * attempt)
            out = model.inference(
                text=sentence, language="ko",
                gpt_cond_latent=lat["gpt_cond_latent"], speaker_embedding=lat["speaker_embedding"],
                temperature=0.3, repetition_penalty=10.0, top_k=30, top_p=0.85,
                enable_text_splitting=False, speed=1.0,
            )
            y = tts_mod.postprocess_tts_audio(out["wav"], sr)
            rate = syllables(sentence) / max(len(y) / sr, 1e-3)
            if RATE_MIN <= rate <= RATE_MAX:
                return y, rate, attempt + 1
        raise SystemExit(f"문장을 제대로 만들지 못했어요({rate:.1f} 음절/초): {sentence}")

    ok = True
    gap = np.zeros(int(GAP_S * sr), dtype=np.float32)
    with tempfile.TemporaryDirectory() as tmp:
        for v in VOICES:
            if args.only and v["id"] not in args.only:
                continue
            if v["speaker"] not in speakers:
                raise SystemExit(f"내장 화자가 없어요: {v['speaker']}")
            lat = speakers[v["speaker"]]
            age = "child" if v["kind"] == "child" else "adult"
            f0_min, f0_max = F0_RANGE[v["kind"]]
            parts: list[np.ndarray] = []
            notes: list[str] = []
            for i, sentence in enumerate(SENTENCES[age]):
                y, rate, tries = say(lat, sentence, v["seed"] * 100 + i)
                parts += [y, gap]
                notes.append(f"{rate:.1f}" + (f"(×{tries})" if tries > 1 else ""))
            raw = os.path.join(tmp, v["id"] + ".raw.wav")
            sf.write(raw, np.concatenate(parts[:-1]), sr, subtype="PCM_16")
            base_f0 = median_f0(raw)[0]

            # 임시 폴더에 먼저 만들고, 검사를 통과했을 때만 out_dir 의 파일을 바꾼다
            new = Path(tmp) / (v["id"] + ".mp3")
            dst = out_dir / new.name
            shift_to_mp3(ffmpeg, raw, str(new), sr, v["shift"])
            med, lo, hi = median_f0(str(new))
            total = float(librosa.get_duration(path=str(new)))
            ref = os.path.join(tmp, v["id"] + ".ref.wav")
            voiced = prepare_reference_audio(new.read_bytes(), ref)   # 서버가 받는 그대로 — 짧거나 못 읽으면 예외
            good = f0_min <= med <= f0_max and DUR_MIN <= total <= DUR_MAX and voiced >= VOICED_MIN
            print(f"{v['id']:7s} {v['speaker']:16s} x{v['shift']:.2f}  원래 {base_f0:5.1f}Hz → {med:5.1f}Hz "
                  f"({lo:5.1f}~{hi:5.1f})  길이 {total:5.2f}s  말소리 {voiced:5.2f}s  음절/초 {' '.join(notes)}  "
                  f"{new.stat().st_size:,}B  {'OK' if good else '범위 밖'}", flush=True)

            if args.clone:
                clone = os.path.join(tmp, v["id"] + ".clone.wav")
                torch.manual_seed(v["seed"])
                tts_mod.synthesize_voice(CLONE_TEXT[age], ref, clone)
                cmed, clo, chi = median_f0(clone)
                cgood = f0_min - CLONE_MARGIN <= cmed <= f0_max + CLONE_MARGIN
                good = good and cgood
                print(f"        복제 합성 {cmed:5.1f}Hz ({clo:5.1f}~{chi:5.1f})  {'OK' if cgood else '범위 밖'}", flush=True)

            if good:
                shutil.copyfile(new, dst)
            else:
                print(f"        {dst.name} 은 바꾸지 않았어요(있던 파일 그대로).", flush=True)
            ok = ok and good
    print("모두 범위 안" if ok else "범위를 벗어난 항목이 있어요", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

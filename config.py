import os

# === 경로 설정 ===
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(BASE_DIR, "output")

# SadTalker 경로 (git clone https://github.com/OpenTalker/SadTalker)
SADTALKER_DIR = os.path.join(BASE_DIR, "SadTalker")
SADTALKER_CHECKPOINT_DIR = os.path.join(SADTALKER_DIR, "checkpoints")
SADTALKER_RESULT_DIR = os.path.join(OUTPUT_DIR, "results")

# 임시 파일 경로
REF_AUDIO_PATH = os.path.join(OUTPUT_DIR, "ref_audio.wav")
SOURCE_IMAGE_PATH = os.path.join(OUTPUT_DIR, "source.jpg")
TEMP_VOICE_PATH = os.path.join(OUTPUT_DIR, "temp_voice.wav")

# === LLM 설정 ===
LLM_MODEL = "llama3.1"
LLM_TEMPERATURE = 0.7

# === TTS 설정 ===
TTS_MODEL = "tts_models/multilingual/multi-dataset/xtts_v2"
TTS_LANGUAGE = "ko"

# === 디렉토리 자동 생성 ===
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(SADTALKER_RESULT_DIR, exist_ok=True)

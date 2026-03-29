# SoCall

**AI 영상통화 말벗 서비스 for 사회복지**

돌아가신 가족이나 지인을 그리워하는 노인분들을 위한 AI 말벗 도우미입니다.
업로드한 사진, 목소리, 대화 내역을 바탕으로 고인의 모습과 말투를 재현하여 영상통화처럼 대화할 수 있습니다.

---

## 프로젝트 구조

```
SoCall/
├── app.py              # Streamlit UI 진입점
├── config.py           # 경로 및 모델 설정값
├── pipeline.py         # AI 파이프라인 (LLM + TTS + SadTalker)
├── requirements.txt    # Python 의존성
├── assets/             # 샘플 데이터
│   ├── sample_photo.png
│   ├── sample_voice.wav
│   └── sample_chat.txt
├── output/             # 생성된 파일 (gitignored)
│   └── results/        # SadTalker 영상 출력
├── SadTalker/          # 토킹헤드 엔진 (별도 clone)
└── venv/               # Python 가상환경
```

## 핵심 파일 설명

| 파일 | 역할 |
|------|------|
| `app.py` | Streamlit 웹앱. 사이드바(업로드), 통화 화면(영상 재생), 채팅 인터페이스 구성 |
| `config.py` | 모든 경로(`OUTPUT_DIR`, `SADTALKER_DIR` 등)와 모델 설정(`LLM_MODEL`, `TTS_MODEL` 등) 집중 관리 |
| `pipeline.py` | UI에 의존하지 않는 순수 파이프라인. LLM 응답 생성, TTS 음성 합성, SadTalker 영상 생성 담당 |

## 기술 스택

| 구성 요소 | 기술 |
|-----------|------|
| UI | Streamlit |
| LLM | Ollama (`llama3.1`) via LangChain |
| TTS | Coqui TTS (`xtts_v2` multilingual, 음성 클로닝) |
| 토킹헤드 | SadTalker (사진 + 음성 → 입 움직이는 영상) |
| GPU | CUDA (PyTorch) |

---

## 상세 작동 순서도

```
┌─────────────────────────────────────────────────────────────┐
│                        app.py (Streamlit)                   │
│                                                             │
│  ┌──────────────────────────────────┐                       │
│  │        render_sidebar()          │                       │
│  │                                  │                       │
│  │  1. 인물 사진 업로드 (jpg/png)   │                       │
│  │  2. 목소리 샘플 업로드 (wav/mp3) │                       │
│  │  3. 대화 내역 입력 (텍스트)      │                       │
│  │  4. [설정 완료] 클릭             │                       │
│  └──────────┬───────────────────────┘                       │
│             │                                               │
│             ▼                                               │
│  ┌──────────────────────────────────┐                       │
│  │  파일 저장                       │                       │
│  │  - 음성 → output/ref_audio.wav   │                       │
│  │  - 사진 → output/source.jpg      │                       │
│  └──────────┬───────────────────────┘                       │
│             │                                               │
│             ▼                                               │
│  ┌──────────────────────────────────┐                       │
│  │  build_persona(chat_data)        │  ← pipeline.py       │
│  │                                  │                       │
│  │  대화 내역(최대 2000자)으로      │                       │
│  │  페르소나 시스템 프롬프트 생성   │                       │
│  │  → session_state.persona 저장    │                       │
│  │  → session_state.ready = True    │                       │
│  └──────────────────────────────────┘                       │
│                                                             │
│  ═══════════════════════════════════════════                 │
│         사용자가 채팅 입력 시 (handle_chat)                  │
│  ═══════════════════════════════════════════                 │
│                                                             │
│  ┌──────────────────────────────────┐                       │
│  │  Step 1: LLM 텍스트 생성        │  ← pipeline.py       │
│  │  generate_response()             │                       │
│  │                                  │                       │
│  │  - 페르소나 시스템 프롬프트      │                       │
│  │  - 최근 10턴 대화 히스토리       │                       │
│  │  - 사용자 입력                   │                       │
│  │         │                        │                       │
│  │         ▼                        │                       │
│  │  ChatOllama (llama3.1)           │                       │
│  │  → ChatPromptTemplate            │                       │
│  │  → StrOutputParser               │                       │
│  │  → 응답 텍스트 반환              │                       │
│  └──────────┬───────────────────────┘                       │
│             │                                               │
│             ▼                                               │
│  ┌──────────────────────────────────┐                       │
│  │  Step 2: TTS 음성 합성          │  ← pipeline.py       │
│  │  synthesize_voice()              │                       │
│  │                                  │                       │
│  │  - 응답 텍스트 + ref_audio.wav   │                       │
│  │         │                        │                       │
│  │         ▼                        │                       │
│  │  XTTS v2 (음성 클로닝)          │                       │
│  │  → output/temp_voice.wav 생성    │                       │
│  └──────────┬───────────────────────┘                       │
│             │                                               │
│             ▼                                               │
│  ┌──────────────────────────────────┐                       │
│  │  Step 3: 토킹헤드 영상 생성     │  ← pipeline.py       │
│  │  animate_avatar()                │                       │
│  │                                  │                       │
│  │  - source.jpg + temp_voice.wav   │                       │
│  │         │                        │                       │
│  │         ▼                        │                       │
│  │  SadTalker inference.py          │                       │
│  │  (subprocess 호출)               │                       │
│  │  --enhancer gfpgan               │                       │
│  │  --still --preprocess crop       │                       │
│  │  → output/results/**/*.mp4       │                       │
│  └──────────┬───────────────────────┘                       │
│             │                                               │
│             ▼                                               │
│  ┌──────────────────────────────────┐                       │
│  │  Step 4: 영상 재생               │                       │
│  │  render_video_screen()           │                       │
│  │                                  │                       │
│  │  session_state.last_video에 저장 │                       │
│  │  st.rerun() → 통화 화면에 재생   │                       │
│  └──────────────────────────────────┘                       │
└─────────────────────────────────────────────────────────────┘
```

### 모델 싱글턴 로딩

`pipeline.py`는 TTS 모델과 LLM 인스턴스를 전역 싱글턴으로 캐싱합니다:

- `get_tts_model()` — XTTS v2를 CUDA/CPU 디바이스에 한 번만 로드
- `get_llm()` — ChatOllama 인스턴스를 한 번만 생성

첫 요청 시 로딩 후, 이후 요청은 캐싱된 모델을 재사용합니다.

---

## 설치 및 실행

### 사전 요구사항

- Python 3.10+
- CUDA 지원 GPU (권장)
- Ollama 실행 중 (`ollama serve` & `ollama pull llama3.1`)
- ffmpeg 설치

### 1. 프로젝트 클론

```bash
git clone <repo-url> SoCall
cd SoCall
```

### 2. SadTalker 설치

```bash
git clone https://github.com/OpenTalker/SadTalker.git
# SadTalker/checkpoints/ 에 모델 가중치 다운로드 필요
```

### 3. 의존성 설치

```bash
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
pip install TTS  # Coqui TTS 별도 설치
```

> **주의:** `numpy<2.0.0`, `transformers==4.36.2` 버전 고정 필수 (TTS 호환성)

### 4. 실행

```bash
streamlit run app.py
```

---

## 설정값 (config.py)

| 설정 | 기본값 | 설명 |
|------|--------|------|
| `LLM_MODEL` | `llama3.1` | Ollama LLM 모델명 |
| `LLM_TEMPERATURE` | `0.7` | 응답 창의성 (0~1) |
| `TTS_MODEL` | `xtts_v2` | Coqui TTS 모델 |
| `TTS_LANGUAGE` | `ko` | TTS 언어 (한국어) |
| `SADTALKER_DIR` | `./SadTalker` | SadTalker 경로 |

## 라이선스

[LICENSE](LICENSE) 파일 참조

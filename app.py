"""
SoCall - AI 말벗 도우미 서비스
Streamlit UI 진입점
"""

import warnings
warnings.filterwarnings("ignore", message=".*_register_pytree_node.*")
warnings.filterwarnings("ignore", message=".*Torchaudio.*backend.*")

import os
import streamlit as st

from config import REF_AUDIO_PATH, SOURCE_IMAGE_PATH
from pipeline import (
    build_persona,
    generate_response,
    synthesize_voice,
    animate_avatar,
    AvatarError,
)


def render_sidebar():
    """사이드바: 인물 사진, 목소리 샘플, 대화 내역 업로드"""
    with st.sidebar:
        st.header("⚙️ 데이터 설정")
        uploaded_photo = st.file_uploader("1. 인물 사진", type=["jpg", "png"])
        uploaded_audio = st.file_uploader("2. 목소리 샘플", type=["wav", "mp3"])
        chat_data = st.text_area("3. 대화 내역", height=150)

        if st.button("설정 완료"):
            if chat_data and uploaded_audio:
                # 오디오 파일 저장
                with open(REF_AUDIO_PATH, "wb") as f:
                    f.write(uploaded_audio.getbuffer())

                # 사진 파일 저장
                if uploaded_photo:
                    with open(SOURCE_IMAGE_PATH, "wb") as f:
                        f.write(uploaded_photo.getbuffer())

                st.session_state.persona = build_persona(chat_data)
                st.session_state.ready = True
                st.success("준비 완료!")
            else:
                st.warning("대화 내역과 목소리 샘플은 필수입니다.")

        return uploaded_photo


def render_video_screen(uploaded_photo):
    """통화 화면: 영상 재생 또는 대기 이미지"""
    st.subheader("📺 통화 화면")

    last_video = st.session_state.get("last_video")
    if last_video and os.path.exists(last_video):
        st.video(last_video)
    elif uploaded_photo:
        st.image(uploaded_photo, caption="연결 대기 중...", width=500)
    else:
        st.info("사진과 목소리를 업로드해주세요.")


def handle_chat():
    """채팅: 사용자 입력 → LLM 응답 → TTS → 아바타 영상 생성"""
    st.subheader("💬 대화")

    if "messages" not in st.session_state:
        st.session_state.messages = []

    # 대화 기록 표시
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.write(msg["content"])

    user_input = st.chat_input("말씀을 입력하세요...")

    if not user_input or "ready" not in st.session_state:
        return

    # 사용자 메시지 저장 및 표시
    st.session_state.messages.append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.write(user_input)

    with st.chat_message("assistant"):
        with st.spinner("답변 생성 및 영상 합성 중..."):
            # 1. LLM 텍스트 생성 (대화 히스토리 포함)
            try:
                response_text = generate_response(
                    user_input,
                    st.session_state.persona,
                    st.session_state.messages,
                )
            except Exception as e:
                response_text = f"말하기가 좀 어렵네. (오류: {str(e)})"

            st.write(response_text)

            # 2. 응답 메시지 저장 (st.rerun() 전에 반드시 저장)
            st.session_state.messages.append(
                {"role": "assistant", "content": response_text}
            )

            # 3. 음성 합성
            audio_file = synthesize_voice(response_text, REF_AUDIO_PATH)

            # 4. 아바타 영상 생성
            if audio_file and os.path.exists(SOURCE_IMAGE_PATH):
                try:
                    st.info("🚀 AI 아바타가 표정을 짓고 있습니다... (GPU 연산 중)")
                    video_file = animate_avatar(SOURCE_IMAGE_PATH, audio_file)
                    st.session_state.last_video = video_file
                    st.rerun()
                except AvatarError as e:
                    st.error(str(e))


def main():
    st.set_page_config(page_title="AI 말벗 도우미", layout="wide")
    st.title("👵 AI 말벗 도우미 서비스")
    st.info("SadTalker & XTTS v2 기반 실시간 구동 시스템")

    uploaded_photo = render_sidebar()

    col1, col2 = st.columns([1.5, 1])
    with col1:
        render_video_screen(uploaded_photo)
    with col2:
        handle_chat()


if __name__ == "__main__":
    main()

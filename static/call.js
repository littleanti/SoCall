/**
 * SoCall 통화 화면 — 영상 상태 머신 + 메시지 전송
 *
 * 상태: LOADING → IDLE ⇄ WAITING → PLAYING → IDLE
 *
 * 영상: 항상 muted (브라우저 autoplay 정책 보장)
 * 오디오: Web Audio API (AudioContext) — 사용자 제스처에서 unlock
 */

const idleA = document.getElementById('video-idle-a');
const idleB = document.getElementById('video-idle-b');
const videoResponse = document.getElementById('video-response');
const loadingOverlay = document.getElementById('loading-overlay');
const statusText = document.getElementById('status-text');
const chatArea = document.getElementById('chat-area');
const msgInput = document.getElementById('msg-input');
const sendBtn = document.getElementById('send-btn');
const endBtn = document.getElementById('end-btn');

let idleBlobs = [];
let idleIndex = 0;
let activeBuf = idleA;
let standbyBuf = idleB;
let currentJobId = null;
let ws = null;
let keepaliveId = null;

// Web Audio API — 사용자 제스처에서 생성/resume하면 이후 자유롭게 재생 가능
let audioCtx = null;
let currentAudioSource = null;

// ──────────────────────────────────────────────
// 초기화
// ──────────────────────────────────────────────

async function init() {
    statusText.textContent = '연결 중...';

    const resp = await fetch(`/api/idle/${SESSION_ID}`);
    const data = await resp.json();

    for (const url of data.idle_videos) {
        const blob = await fetch(url).then(r => r.blob());
        idleBlobs.push(URL.createObjectURL(blob));
    }

    connectWebSocket();
    playNextIdle();
    statusText.textContent = '연결됨';
    loadHistory();
}

// ──────────────────────────────────────────────
// Idle 영상 순환 (더블 버퍼링)
// ──────────────────────────────────────────────

function pickNextIndex() {
    if (idleBlobs.length <= 1) return 0;
    let next;
    do { next = Math.floor(Math.random() * idleBlobs.length); }
    while (next === idleIndex);
    return next;
}

function preloadStandby() {
    const nextIdx = pickNextIndex();
    standbyBuf.src = idleBlobs[nextIdx];
    standbyBuf.load();
    standbyBuf._idleIndex = nextIdx;
}

function playNextIdle() {
    if (idleBlobs.length === 0) return;
    activeBuf.src = idleBlobs[idleIndex];
    activeBuf.style.display = 'block';
    activeBuf.play().catch(() => {});
    preloadStandby();
}

function swapToStandby() {
    idleIndex = standbyBuf._idleIndex ?? pickNextIndex();
    standbyBuf.style.display = 'block';
    standbyBuf.play().catch(() => {});
    activeBuf.style.display = 'none';

    const tmp = activeBuf;
    activeBuf = standbyBuf;
    standbyBuf = tmp;

    preloadStandby();
}

function setupIdleListeners(buf) {
    buf.addEventListener('ended', () => {
        if (videoResponse.style.display === 'none') {
            swapToStandby();
        }
    });
}
setupIdleListeners(idleA);
setupIdleListeners(idleB);

// ──────────────────────────────────────────────
// Web Audio API (오디오 재생 전용)
// ──────────────────────────────────────────────

function ensureAudioContext() {
    // 사용자 제스처 안에서 호출해야 unlock됨
    if (!audioCtx) {
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (audioCtx.state === 'suspended') {
        audioCtx.resume();
    }
}

async function playAudioFromUrl(url) {
    if (!audioCtx) return;

    // 이전 오디오 중지
    if (currentAudioSource) {
        try { currentAudioSource.stop(); } catch {}
        currentAudioSource = null;
    }

    try {
        const response = await fetch(url);
        const arrayBuffer = await response.arrayBuffer();
        const audioBuffer = await audioCtx.decodeAudioData(arrayBuffer);

        const source = audioCtx.createBufferSource();
        source.buffer = audioBuffer;
        source.connect(audioCtx.destination);
        source.start(0);
        currentAudioSource = source;
    } catch (e) {
        console.error('Audio playback failed:', e);
    }
}

function stopAudio() {
    if (currentAudioSource) {
        try { currentAudioSource.stop(); } catch {}
        currentAudioSource = null;
    }
}

// ──────────────────────────────────────────────
// 메시지 전송
// ──────────────────────────────────────────────

async function sendMessage() {
    const text = msgInput.value.trim();
    if (!text || currentJobId) return;

    // 사용자 제스처 컨텍스트에서 AudioContext unlock
    ensureAudioContext();

    appendMessage('user', text);
    msgInput.value = '';
    loadingOverlay.style.display = 'flex';
    statusText.textContent = '응답을 준비하고 있어요...';
    sendBtn.disabled = true;

    try {
        const resp = await fetch('/api/message', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: SESSION_ID, text }),
        });
        const data = await resp.json();
        currentJobId = data.job_id;

        if (!ws || ws.readyState !== WebSocket.OPEN) {
            pollJobStatus(data.job_id);
        }
    } catch (err) {
        statusText.textContent = '오류가 발생했습니다';
        loadingOverlay.style.display = 'none';
        sendBtn.disabled = false;
        currentJobId = null;
    }
}

sendBtn.addEventListener('click', sendMessage);
msgInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.isComposing) {
        e.preventDefault();
        sendMessage();
    }
});

// ──────────────────────────────────────────────
// 응답 영상 재생
// ──────────────────────────────────────────────

function playResponse(videoUrl, audioUrl, responseText) {
    console.log('[SoCall] playResponse called', { videoUrl, audioUrl });
    loadingOverlay.style.display = 'none';
    statusText.textContent = '말하는 중...';

    appendMessage('assistant', responseText);

    // idle 숨기기
    activeBuf.style.display = 'none';
    standbyBuf.style.display = 'none';

    // 영상: 항상 muted (autoplay 보장)
    videoResponse.muted = true;
    videoResponse.style.display = 'block';
    videoResponse.src = videoUrl;

    // 영상 로드 → 재생
    const onReady = () => {
        console.log('[SoCall] video ready, playing');
        videoResponse.play().catch((e) => {
            console.error('[SoCall] video play failed:', e);
        });
        // 오디오: Web Audio API로 별도 재생
        playAudioFromUrl(audioUrl);
    };

    videoResponse.addEventListener('canplay', onReady, { once: true });

    // 이미 로드 완료된 경우 대비 (캐시)
    if (videoResponse.readyState >= 3) {
        videoResponse.removeEventListener('canplay', onReady);
        onReady();
    }
}

videoResponse.addEventListener('ended', () => {
    console.log('[SoCall] response video ended, returning to idle');
    videoResponse.style.display = 'none';
    stopAudio();
    swapToStandby();
    statusText.textContent = '연결됨';
    sendBtn.disabled = false;
    currentJobId = null;
});

// ──────────────────────────────────────────────
// WebSocket
// ──────────────────────────────────────────────

function connectWebSocket() {
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${protocol}//${location.host}/ws/${SESSION_ID}`);

    ws.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        console.log('[SoCall] ws message:', msg);
        if (msg.type === 'job_complete' && msg.job_id === currentJobId) {
            if (msg.status === 'done') {
                playResponse(msg.video_url, msg.audio_url, msg.response_text);
            } else {
                statusText.textContent = '오류: ' + (msg.error || '알 수 없는 오류');
                loadingOverlay.style.display = 'none';
                sendBtn.disabled = false;
                currentJobId = null;
            }
        }
    };

    ws.onclose = () => {
        setTimeout(connectWebSocket, 3000);
    };

    // 기존 keepalive 정리 후 새로 설정 (누적 방지)
    if (keepaliveId) clearInterval(keepaliveId);
    keepaliveId = setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send('ping');
        }
    }, 30000);
}

// ──────────────────────────────────────────────
// 폴링 (WebSocket 대체)
// ──────────────────────────────────────────────

async function pollJobStatus(jobId) {
    while (true) {
        await new Promise(r => setTimeout(r, 1500));

        try {
            const resp = await fetch(`/api/status/${SESSION_ID}/${jobId}`);
            const data = await resp.json();

            if (data.status === 'done') {
                playResponse(data.video_url, data.audio_url, data.response_text);
                break;
            } else if (data.status === 'error') {
                statusText.textContent = '오류: ' + (data.error || '알 수 없는 오류');
                loadingOverlay.style.display = 'none';
                sendBtn.disabled = false;
                currentJobId = null;
                break;
            }
        } catch {
            // 네트워크 오류, 계속 재시도
        }
    }
}

// ──────────────────────────────────────────────
// 대화 기록
// ──────────────────────────────────────────────

function appendMessage(role, text) {
    const div = document.createElement('div');
    div.className = `chat-msg chat-${role}`;
    div.textContent = text;
    chatArea.appendChild(div);
    chatArea.scrollTop = chatArea.scrollHeight;
}

async function loadHistory() {
    try {
        const resp = await fetch(`/api/history/${SESSION_ID}`);
        const data = await resp.json();
        for (const msg of data.messages) {
            appendMessage(msg.role, msg.content);
        }
    } catch {}
}

// ──────────────────────────────────────────────
// 통화 종료
// ──────────────────────────────────────────────

endBtn.addEventListener('click', () => {
    stopAudio();
    if (ws) ws.close();
    window.location.href = '/';
});

// ──────────────────────────────────────────────
// 시작
// ──────────────────────────────────────────────

init();

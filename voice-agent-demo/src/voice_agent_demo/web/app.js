const state = {
  socket: null,
  recording: false,
  audioContext: null,
  inputStream: null,
  processor: null,
  outputContext: null,
  nextAudioTime: 0,
  assistantNode: null,
};

const $ = (id) => document.getElementById(id);
const statusText = $("status-text");
const statusDot = $("status-dot");
const micButton = $("mic-button");
const micLabel = $("mic-label");
const micHint = $("mic-hint");
const messages = $("messages");
const emptyState = $("empty-state");
const textForm = $("text-form");
const textInput = $("text-input");
const robotId = "ecommerce-voice-customer-service";

function setStatus(text, kind = "") {
  statusText.textContent = text;
  statusDot.className = `status-dot ${kind}`;
}

function setStage(id, stateText, className = "") {
  const item = $(id);
  item.classList.remove("active", "done");
  if (className) item.classList.add(className);
  item.querySelector(".stage-state").textContent = stateText;
}

function addMessage(role, text) {
  if (emptyState) emptyState.remove();
  const item = document.createElement("article");
  item.className = `message ${role}`;
  item.innerHTML = `<div class="message-label">${role === "user" ? "YOU" : "ASSISTANT"}</div><div class="message-body"></div>`;
  item.querySelector(".message-body").textContent = text;
  messages.appendChild(item);
  messages.scrollTop = messages.scrollHeight;
  return item;
}

function appendAssistantDelta(text) {
  if (!state.assistantNode) state.assistantNode = addMessage("assistant", "");
  const body = state.assistantNode.querySelector(".message-body");
  body.textContent += text;
  messages.scrollTop = messages.scrollHeight;
}

function sendJson(payload) {
  if (state.socket?.readyState === WebSocket.OPEN) state.socket.send(JSON.stringify(payload));
}

function base64ToBytes(value) {
  const binary = atob(value);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

function playPcm16(base64, sampleRate = 24000) {
  const bytes = base64ToBytes(base64);
  const samples = new Int16Array(bytes.buffer, bytes.byteOffset, Math.floor(bytes.byteLength / 2));
  if (!state.outputContext) state.outputContext = new AudioContext({ sampleRate });
  const context = state.outputContext;
  const buffer = context.createBuffer(1, samples.length, sampleRate);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i += 1) channel[i] = samples[i] / 32768;
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.connect(context.destination);
  const startAt = Math.max(context.currentTime + 0.02, state.nextAudioTime);
  source.start(startAt);
  state.nextAudioTime = startAt + buffer.duration;
}

function downsampleToPcm16(input, inputRate, outputRate) {
  if (outputRate === inputRate) {
    const pcm = new Int16Array(input.length);
    for (let i = 0; i < input.length; i += 1) pcm[i] = Math.max(-1, Math.min(1, input[i])) * 32767;
    return pcm.buffer;
  }
  const ratio = inputRate / outputRate;
  const outputLength = Math.round(input.length / ratio);
  const output = new Int16Array(outputLength);
  for (let i = 0; i < outputLength; i += 1) {
    const start = Math.floor(i * ratio);
    const end = Math.min(Math.floor((i + 1) * ratio), input.length);
    let total = 0;
    for (let j = start; j < end; j += 1) total += input[j];
    const value = total / Math.max(1, end - start);
    output[i] = Math.max(-1, Math.min(1, value)) * 32767;
  }
  return output.buffer;
}

async function startRecording() {
  state.inputStream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  state.audioContext = new AudioContext();
  const source = state.audioContext.createMediaStreamSource(state.inputStream);
  state.processor = state.audioContext.createScriptProcessor(4096, 1, 1);
  state.processor.onaudioprocess = (event) => {
    if (!state.recording) return;
    const pcm = downsampleToPcm16(event.inputBuffer.getChannelData(0), state.audioContext.sampleRate, 16000);
    if (state.socket?.readyState === WebSocket.OPEN) state.socket.send(pcm);
  };
  const silent = state.audioContext.createGain();
  silent.gain.value = 0;
  source.connect(state.processor);
  state.processor.connect(silent);
  silent.connect(state.audioContext.destination);
  state.recording = true;
  micButton.classList.add("active");
  micLabel.textContent = "停止说话";
  micHint.textContent = "正在发送 16 kHz PCM 音频；松开或点击停止后等待回复。";
  setStage("asr-stage", "监听中", "active");
}

function stopRecording() {
  state.recording = false;
  state.processor?.disconnect();
  state.inputStream?.getTracks().forEach((track) => track.stop());
  state.audioContext?.close();
  state.processor = null;
  state.inputStream = null;
  micButton.classList.remove("active");
  micLabel.textContent = "开始说话";
  micHint.textContent = "语音已提交，等待识别和回答。";
  setStage("asr-stage", "处理中", "done");
}

function handleEvent(event) {
  if (event.type === "ready") {
    setStatus("已连接", "ready");
    micButton.disabled = false;
    micHint.textContent = "点击开始说话，或使用下方文字输入。";
    if (event.robot) {
      $("robot-name").textContent = event.robot.name;
      $("robot-category").textContent = `${event.robot.category} · 在线`;
      $("robot-description").textContent = event.robot.description;
      $("capability-list").replaceChildren(
        ...event.robot.capabilities.map((capability) => {
          const tag = document.createElement("span");
          tag.textContent = capability;
          return tag;
        }),
      );
    }
  } else if (event.type === "asr_partial") {
    setStage("asr-stage", event.text, "active");
  } else if (event.type === "user_text") {
    addMessage("user", event.text);
    state.assistantNode = null;
    setStage("asr-stage", "完成", "done");
    setStage("llm-stage", "生成中", "active");
  } else if (event.type === "assistant_delta") {
    appendAssistantDelta(event.text);
    setStage("llm-stage", "生成中", "active");
    setStage("tts-stage", "播报中", "active");
  } else if (event.type === "tts_audio") {
    playPcm16(event.audio);
  } else if (event.type === "error") {
    setStatus("连接错误", "error");
    micHint.textContent = event.message;
  }
}

function connect() {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  state.socket = new WebSocket(`${scheme}://${location.host}/ws?robot_id=${encodeURIComponent(robotId)}`);
  state.socket.binaryType = "arraybuffer";
  state.socket.onmessage = (message) => handleEvent(JSON.parse(message.data));
  state.socket.onclose = () => {
    setStatus("已断开", "error");
    micButton.disabled = true;
    if (state.recording) stopRecording();
  };
  state.socket.onerror = () => setStatus("连接错误", "error");
}

micButton.addEventListener("click", async () => {
  if (state.recording) {
    stopRecording();
    return;
  }
  try {
    await startRecording();
  } catch (error) {
    micHint.textContent = `无法访问麦克风：${error.message}`;
  }
});

textForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = textInput.value.trim();
  if (!text) return;
  sendJson({ type: "text", text });
  textInput.value = "";
});

$("clear-button").addEventListener("click", () => {
  messages.innerHTML = "<div class='empty-state' id='empty-state'><span class='empty-mark'>+</span><p>点击麦克风开始说话，或在下方输入文字。</p></div>";
  state.assistantNode = null;
});

connect();

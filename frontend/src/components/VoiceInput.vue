<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from "vue";
import { api, transcribeAudio } from "../api";

const props = defineProps({ disabled: Boolean, active: { type: Boolean, default: true } });
const emit = defineEmits(["transcript", "state-change", "before-start"]);
const phase = ref("idle"), seconds = ref(0), message = ref("");
const pending = computed(() => ["preparing", "listening", "stopping", "recognizing"].includes(phase.value));
let generation = 0, stream, recorder, controller, timer, deadline, audioContext;
const candidates = [
  { format: "webm", mime: "audio/webm;codecs=opus" },
  { format: "webm", mime: "audio/webm" },
  { format: "ogg", mime: "audio/ogg;codecs=opus" },
  { format: "mp4", mime: "audio/mp4" },
  { format: "wav", mime: "audio/wav" },
];
function state(value, text = "") {
  phase.value = value;
  message.value = text;
  emit("state-change", value);
}
function releaseMicrophone() {
  clearInterval(timer);
  clearTimeout(deadline);
  stream?.getTracks().forEach(track => { track.onended = null; track.stop(); });
  stream = null;
}
function cleanup() {
  controller?.abort();
  controller = null;
  if (recorder) {
    recorder.ondataavailable = recorder.onstop = recorder.onerror = null;
    if (recorder.state !== "inactive") recorder.stop();
    recorder = null;
  }
  releaseMicrophone();
  if (audioContext) { audioContext.close().catch(() => {}); audioContext = null; }
}
function cancel() {
  generation++;
  cleanup();
  state("idle", "已取消语音输入，原有文字已保留。");
}
function fail(text) {
  generation++;
  cleanup();
  state("error", text);
}
// Only used when the configured ASR accepts WAV but no native recorder container.
// Browser decoding/resampling avoids adding FFmpeg; source audio is the actual recording.
async function toWav(blob) {
  const Context = window.AudioContext || window.webkitAudioContext;
  audioContext = new Context();
  const context = audioContext;
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const offline = new OfflineAudioContext(1, Math.ceil(decoded.duration * 16000), 16000);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const samples = (await offline.startRendering()).getChannelData(0);
    const buffer = new ArrayBuffer(44 + samples.length * 2), view = new DataView(buffer);
    const ascii = (offset, value) => [...value].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
    ascii(0, "RIFF"); view.setUint32(4, buffer.byteLength - 8, true); ascii(8, "WAVE");
    ascii(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
    view.setUint16(22, 1, true); view.setUint32(24, 16000, true); view.setUint32(28, 32000, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true); ascii(36, "data");
    view.setUint32(40, samples.length * 2, true);
    samples.forEach((sample, i) => { const v = Math.max(-1, Math.min(1, sample)); view.setInt16(44 + i * 2, v * (v < 0 ? 32768 : 32767), true); });
    return new Blob([buffer], { type: "audio/wav" });
  } finally {
    await context.close().catch(() => {});
    if (audioContext === context) audioContext = null;
  }
}
function stop() {
  if (phase.value !== "listening") return;
  state("stopping", "正在结束录音…");
  recorder.stop();
  releaseMicrophone();
}
async function start() {
  if (pending.value || props.disabled || !props.active) return;
  emit("before-start"); // Stop TTS before even requesting microphone access.
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    fail("当前浏览器不支持录音。请使用Chrome或Edge，通过localhost或HTTPS访问；仍可直接输入文字。");
    return;
  }
  const request = ++generation;
  controller = new AbortController();
  seconds.value = 0;
  state("preparing", "正在检查语音服务与麦克风权限…");
  try {
    const settings = await api("/speech/config", { signal: controller.signal });
    if (request !== generation) return;
    if (!settings.configured) throw new Error("语音识别服务尚未配置，请设置后端ASR配置；可继续使用文字输入。");
    const native = candidates.find(c => settings.formats.includes(c.format) && MediaRecorder.isTypeSupported(c.mime));
    const chosen = native || (settings.formats.includes("wav") && candidates.find(c => MediaRecorder.isTypeSupported(c.mime)));
    if (!chosen) throw new Error("浏览器录音格式与当前ASR服务不兼容，请使用文字输入或调整服务支持格式。");
    const convert = !native || settings.engine === "sensevoice";
    const acquired = await navigator.mediaDevices.getUserMedia({ audio: true });
    if (request !== generation || !props.active || props.disabled) {
      acquired.getTracks().forEach(track => track.stop());
      return;
    }
    stream = acquired;
    stream.getTracks().forEach(track => { track.onended = () => { if (request === generation) fail("麦克风已断开，录音已取消。请重新录音或使用文字输入。"); }; });
    const media = new MediaRecorder(stream, { mimeType: chosen.mime });
    recorder = media;
    let chunks = [], bytes = 0;
    media.ondataavailable = event => {
      if (request !== generation || !event.data.size) return;
      chunks.push(event.data);
      bytes += event.data.size;
      if (bytes > Math.min(settings.max_bytes, 10 * 1024 * 1024)) {
        chunks = [];
        fail("录音超过10MB，已取消。请缩短录音后重试。");
      }
    };
    media.onerror = () => { if (request === generation) fail("浏览器录音失败，已释放麦克风。请重新录音或使用文字输入。"); };
    media.onstop = async () => {
      if (request !== generation) return;
      releaseMicrophone();
      recorder = null;
      let blob = new Blob(chunks, { type: media.mimeType || chosen.mime });
      chunks = [];
      if (!blob.size) { fail("没有录到音频，请重新录音。"); return; }
      try {
        state("stopping", convert ? "正在准备录音文件…" : "正在提交录音…");
        if (convert) blob = await toWav(blob);
        if (request !== generation) return;
        if (blob.size > 10 * 1024 * 1024) throw new Error("音频超过10MB，请缩短录音。");
        state("recognizing", "正在识别语音，可取消识别。");
        const result = await transcribeAudio(blob, convert ? "wav" : chosen.format, controller.signal);
        if (request !== generation || !props.active) return;
        if (typeof result.text !== "string" || !result.text.trim()) throw new Error("未识别到有效文字，请重新录音。");
        emit("transcript", result.text.trim());
        state("ready", "识别文字已追加到输入框，请确认或修改后发送。");
      } catch (error) {
        if (request === generation) fail(error.message || "语音识别失败，请重新录音或使用文字输入。");
      } finally {
        blob = null;
        if (request === generation) controller = null;
      }
    };
    media.start(250);
    state("listening", "正在录音，最长60秒。");
    const started = performance.now();
    timer = setInterval(() => { seconds.value = Math.min(60, Math.floor((performance.now() - started) / 1000)); }, 250);
    deadline = setTimeout(stop, Math.min(60, settings.max_seconds) * 1000);
  } catch (error) {
    if (request !== generation) return;
    const text = {
      NotAllowedError: "麦克风权限未获允许。请在浏览器中授权，或继续使用文字输入。",
      NotFoundError: "未找到可用麦克风，请连接设备或使用文字输入。",
      NotReadableError: "无法读取麦克风，可能被其他应用占用；可继续使用文字输入。",
    }[error.name];
    fail(text || error.message || "无法开始录音，请使用文字输入。");
  }
}
function hidden() { if (document.hidden && pending.value) cancel(); }
function leaving() { if (pending.value) cancel(); }
watch(() => [props.active, props.disabled], ([active, disabled]) => { if ((!active || disabled) && pending.value) cancel(); });
onMounted(() => { document.addEventListener("visibilitychange", hidden); window.addEventListener("pagehide", leaving); });
onBeforeUnmount(() => {
  generation++;
  cleanup();
  document.removeEventListener("visibilitychange", hidden);
  window.removeEventListener("pagehide", leaving);
});
</script>

<template>
  <div class="voice-input" :data-phase="phase">
    <div class="voice-actions">
      <el-button v-if="!pending" :disabled="disabled || !active" @click="start" aria-label="开始语音输入">
        <svg width="16" height="18" viewBox="0 0 20 24" fill="none" aria-hidden="true"><rect x="6" y="1" width="8" height="14" rx="4" stroke="currentColor" stroke-width="1.7"/><path d="M2 10v2a8 8 0 0 0 16 0v-2M10 20v3M6 23h8" stroke="currentColor" stroke-width="1.7"/></svg>语音输入
      </el-button>
      <el-button v-if="phase === 'listening'" type="primary" @click="stop">结束录音</el-button>
      <el-button v-if="pending" @click="cancel">{{ phase === 'recognizing' ? '取消识别' : '取消录音' }}</el-button>
      <span v-if="phase === 'listening'" class="voice-timer">录音 {{ String(seconds).padStart(2, '0') }} / 60 秒</span>
      <span v-else-if="!message" class="voice-hint">录音后识别为文字，由您确认发送</span>
    </div>
    <p v-if="message" class="voice-message" :class="{ 'voice-error': phase === 'error' }" role="status">{{ message }}</p>
  </div>
</template>

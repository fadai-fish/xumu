import { onBeforeUnmount, onMounted, ref } from "vue";
import { synthesizeSpeech } from "../api";
import { speechSegments } from "../components/speechText";

export function useSpeechPlayback() {
  const phase = ref("idle"), mouthOpen = ref(0), message = ref(""), needsPlay = ref(false);
  let generation = 0, controller, context, audio, source, analyser, url, frame;
  let segments = [], position = 0;
  function closeMouth() { cancelAnimationFrame(frame); mouthOpen.value = 0; }
  function releaseAudio() {
    closeMouth();
    if (audio) {
      audio.onplaying = audio.onended = audio.onerror = audio.onpause = audio.onwaiting = null;
      audio.pause(); audio.removeAttribute("src"); audio.load(); audio = null;
    }
    source?.disconnect(); analyser?.disconnect(); source = analyser = null;
    if (url) URL.revokeObjectURL(url);
    url = null;
    needsPlay.value = false;
  }
  function closeContext() {
    if (context) { context.onstatechange = null; context.close().catch(() => {}); context = null; }
  }
  function stop(keepContext = false) {
    generation++;
    controller?.abort(); controller = null;
    releaseAudio();
    if (!keepContext) closeContext();
    segments = []; position = 0;
    phase.value = "idle"; message.value = "";
  }
  // Called synchronously from actual user clicks; no background autoplay unlocking.
  function unlock() {
    try {
      const Context = window.AudioContext || window.webkitAudioContext;
      if (!Context) throw new Error("浏览器不支持Web Audio，请继续查看文字报告。");
      if (!context || context.state === "closed") context = new Context();
      context.resume().catch(() => {});
    } catch (error) { message.value = error.message; return false; }
    return true;
  }
  function fail(text) {
    stop(); phase.value = "error"; message.value = text;
  }
  function animate(id) {
    if (id !== generation || phase.value !== "speaking" || !analyser || !audio || audio.paused) { closeMouth(); return; }
    const samples = new Float32Array(analyser.fftSize);
    analyser.getFloatTimeDomainData(samples);
    const rms = Math.sqrt(samples.reduce((sum, n) => sum + n * n, 0) / samples.length);
    const target = rms < 0.008 ? 0 : Math.min(1, (rms - 0.008) * 9);
    mouthOpen.value = target === 0 ? 0 : mouthOpen.value * 0.45 + target * 0.55;
    frame = requestAnimationFrame(() => animate(id));
  }
  async function playAudio(id) {
    if (id !== generation || !audio) return;
    if (context?.state !== "running") {
      phase.value = "idle"; needsPlay.value = true;
      message.value = "音频已准备好，点击播放语音。";
      return;
    }
    try {
      if (!source) {
        source = context.createMediaElementSource(audio);
        analyser = context.createAnalyser(); analyser.fftSize = 512;
        source.connect(analyser); analyser.connect(context.destination);
        context.onstatechange = () => {
          if (id === generation && context?.state !== "running" && audio) {
            audio.pause(); closeMouth(); phase.value = "idle"; needsPlay.value = true;
            message.value = "音频已暂停，请点击播放语音。";
          }
        };
      }
      await audio.play();
    }
    catch (error) {
      if (id !== generation) return;
      closeMouth();
      if (error.name === "NotAllowedError") {
        phase.value = "idle"; needsPlay.value = true; message.value = "浏览器限制自动播放，请点击播放语音。";
      } else fail("语音播放失败，请重试；文字报告仍可查看。");
    }
  }
  function resume() {
    if (!audio || !unlock()) return;
    const id = generation;
    // resume() is invoked within this click, even when its promise resolves asynchronously.
    context.resume().then(() => playAudio(id)).catch(() => {
      if (id === generation) { needsPlay.value = true; message.value = "请允许浏览器播放声音后重试。"; }
    });
  }
  async function next(id) {
    try {
      phase.value = "synthesizing"; message.value = "正在准备语音…";
      controller = new AbortController();
      const blob = await synthesizeSpeech(segments[position], controller.signal);
      if (id !== generation) return;
      controller = null;
      releaseAudio();
      url = URL.createObjectURL(blob);
      audio = new Audio(url);
      audio.onplaying = () => {
        if (id !== generation) return;
        phase.value = "speaking"; needsPlay.value = false; message.value = "正在语音播报";
        closeMouth(); animate(id);
      };
      audio.onwaiting = () => { closeMouth(); needsPlay.value = true; phase.value = "idle"; message.value = "正在缓冲音频…"; };
      audio.onpause = () => { closeMouth(); if (phase.value === "speaking") phase.value = "idle"; };
      audio.onerror = () => { if (id === generation) fail("音频无法播放，请重新播报或查看文字报告。"); };
      audio.onended = () => {
        if (id !== generation) return;
        releaseAudio(); position++;
        if (position < segments.length) next(id);
        else { stop(); message.value = "播报结束"; }
      };
      await playAudio(id);
    } catch (error) {
      if (id === generation && error.name !== "AbortError") fail(error.message || "语音服务暂时不可用，请查看文字报告。");
    }
  }
  function speak(text, automatic = false) {
    stop(true);
    if (!automatic && !unlock()) { fail(message.value); return; }
    try {
      segments = speechSegments(text);
      if (!segments.length) throw new Error("暂无可播报文字。");
      next(generation);
    } catch (error) { fail(error.message); }
  }
  function hidden() { if (document.hidden) stop(); }
  function leaving() { stop(); }
  onMounted(() => { document.addEventListener("visibilitychange", hidden); window.addEventListener("pagehide", leaving); });
  onBeforeUnmount(() => {
    stop(); document.removeEventListener("visibilitychange", hidden); window.removeEventListener("pagehide", leaving);
  });
  return { phase, mouthOpen, message, needsPlay, stop, speak, resume, unlock };
}

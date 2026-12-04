<script setup>
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue';
import { api, streamDecision } from '../api';
import DigitalHuman from '../components/DigitalHuman.vue';
import VoiceInput from '../components/VoiceInput.vue';
import ChatTurn from '../components/ChatTurn.vue';
import { taskTurns, readAttachments } from '../components/chatMessages';
import { taskSpeech } from '../components/speechText';
import { useSpeechPlayback } from '../composables/useSpeechPlayback';
const props = defineProps({ selectedSession: Object, active: { type: Boolean, default: true } });
const emit = defineEmits(['busy', 'session-updated']);
const session = ref(null), tasks = ref([]), question = ref(''), objects = ref([]), groups = ref([]), attachments = ref([]), scenario = ref(null);
const busy = ref(false), fetching = ref(false), error = ref(''), uncertain = ref(false), objectError = ref(''), loading = ref(false);
const voicePhase = ref('idle'), voiceKey = ref(''), playingKey = ref(''), activeTaskId = ref(null), runningTaskId = ref(null), partial = ref(null), messages = ref(null);
const voiceBusy = computed(() => ['preparing','listening','stopping','recognizing'].includes(voicePhase.value));
const blockedTask = computed(() => tasks.value.find(t => ['running','waiting_input'].includes(t.status)));
const inputDisabled = computed(() => busy.value || fetching.value || voiceBusy.value || !!blockedTask.value || uncertain.value);
const entries = computed(() => tasks.value.map(task => ({ task, turns: taskTurns(task) })));
const hasMessages = computed(() => tasks.value.length > 0);
const { phase: speechPhase, mouthOpen, message: speechMessage, needsPlay, stop, speak, resume, unlock } = useSpeechPlayback();
function savedAutoSpeech() { try { return sessionStorage.getItem('xumu.autoSpeech') === 'true'; } catch { return false; } }
const autoSpeech = ref(savedAutoSpeech());
function stopSpeech() { stop(); playingKey.value = ''; }
function setAutoSpeech(value) { autoSpeech.value = value; try { sessionStorage.setItem('xumu.autoSpeech', String(value)); } catch { /* Optional preference. */ } if (value) unlock(); else stopSpeech(); }
function voiceStart(key) { stopSpeech(); voiceKey.value = key; }
function voiceState(phase, key) { voiceKey.value = key; voicePhase.value = phase; }
function appendTranscript(text) { if (props.active && !busy.value) question.value = question.value ? `${question.value}\n${text}` : text; }
function speechText(turn, task) {
  return taskSpeech(turn.question ? { status: 'waiting_input', pending_question: { question: turn.question } } : task).text;
}
function play(turn, task, automatic = false) {
  if (!props.active || busy.value || fetching.value || voiceBusy.value) return;
  if (playingKey.value === turn.key && needsPlay.value && !automatic) { resume(); return; }
  const text = speechText(turn, task);
  if (text) { playingKey.value = turn.key; speak(text, automatic); }
}
function humanState(turn) {
  if (playingKey.value === turn.key && ['speaking','synthesizing'].includes(speechPhase.value)) return speechPhase.value;
  if (voiceKey.value === turn.key && ['listening','recognizing'].includes(voicePhase.value)) return voicePhase.value;
  if (busy.value && activeTaskId.value === turn.trace.id && turn.last) return 'thinking';
  return turn.waiting ? 'waiting' : turn.status === 'failed' ? 'error' : 'idle';
}
const welcomeState = computed(() => ['listening','recognizing'].includes(voicePhase.value) ? voicePhase.value : busy.value ? 'thinking' : 'idle');
let controller, loadController, viewRequest = 0, requestGeneration = 0, stickBottom = true;
watch(() => busy.value || fetching.value || voiceBusy.value, value => emit('busy', value), { flush: 'sync' });
watch(() => props.active, active => { if (!active) stopSpeech(); });
function onScroll() { const el = messages.value; if (el) stickBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 100; }
async function follow(force = false) { await nextTick(); if (messages.value && (force || stickBottom)) messages.value.scrollTop = messages.value.scrollHeight; }
async function loadSession(id, force = false) {
  if (voiceBusy.value || (!force && session.value?.id === id)) return;
  const request = ++viewRequest;
  loadController?.abort(); loadController = new AbortController();
  stopSpeech(); voicePhase.value = 'idle'; voiceKey.value = ''; partial.value = null; activeTaskId.value = null;
  error.value = ''; uncertain.value = false; question.value = ''; attachments.value = []; objects.value = []; scenario.value = null;
  if (!id) { session.value = null; tasks.value = []; fetching.value = false; return; }
  fetching.value = true;
  // Never show the previous session's messages under a newly selected title.
  if (session.value?.id !== id) { tasks.value = []; session.value = null; }
  try {
    const result = await api(`/decision/sessions/${encodeURIComponent(id)}`, { signal: loadController.signal });
    if (request === viewRequest) {
      session.value = result; tasks.value = result.tasks;
      // A task can keep streaming in the background while another session is displayed.
      // Restore its id on return so later SSE events keep applying instead of being skipped.
      activeTaskId.value = result.tasks.some(t => t.id === runningTaskId.value) ? runningTaskId.value : null;
      stickBottom = true; follow(true);
    }
  } catch (e) { if (request === viewRequest && e.name !== 'AbortError') { error.value = e.message; uncertain.value = true; } }
  finally { if (request === viewRequest) fetching.value = false; }
}
watch(() => props.selectedSession?.id, id => loadSession(id), { immediate: true });
// Renaming a session updates its metadata without reloading or replaying its Tasks.
watch(() => props.selectedSession, selected => {
  if (selected?.id === session.value?.id && selected?.title) {
    session.value.title = selected.title;
    if (selected.title_is_manual != null) session.value.title_is_manual = selected.title_is_manual;
  }
});
async function loadObjects() {
  loading.value = true; objectError.value = '';
  try {
    const lists = await Promise.all(['pig_batches','pig_houses','breeding_pigs'].map(t => api(`/${t}`)));
    groups.value = lists.map((r,i) => ({ label: ['猪群','猪舍','种猪'][i], items: r.items.map(o => ({ value: `${['batch','house','pig'][i]}:${o[['batch_id','house_id','pig_id'][i]]}`, label: `${o[['batch_id','house_id','pig_id'][i]]} · ${o.name || o.breed}` })) }));
  } catch (e) { objectError.value = e.message; } finally { loading.value = false; }
}
function chooseScene(s, index) { question.value = s.example; scenario.value = ['nutrition','environment','breeding','production'][index]; }
function chooseFiles(event) { attachments.value = Array.from(event.target.files || []); event.target.value = ''; }
function upsert(data) { const index = tasks.value.findIndex(t => t.id === data.id); if (index < 0) tasks.value.push(data); else tasks.value[index] = data; }
function notifySession() { if (session.value) emit('session-updated', { id: session.value.id, title: session.value.title }); }
async function submit(replyData = null) {
  if (busy.value || fetching.value || voiceBusy.value || uncertain.value || !props.active) return;
  const isReply = !!replyData;
  if (isReply ? blockedTask.value?.id !== replyData.taskId || blockedTask.value.status !== 'waiting_input' : !!blockedTask.value) return;
  const text = (isReply ? replyData.answer : question.value).trim();
  if (!text) { error.value = '请填写问题或补充说明。'; return; }
  stopSpeech(); if (autoSpeech.value) unlock();
  voicePhase.value = 'idle'; activeTaskId.value = isReply ? replyData.taskId : null;
  busy.value = true; error.value = ''; partial.value = null;
  const generation = ++requestGeneration;
  let requestSent = false, terminal = null, runningSessionId = null;
  try {
    const files = await readAttachments(isReply ? replyData.files : attachments.value);
    const payload = isReply ? { answer: text } : { question: text, objects: objects.value.map(v => { const [object_type, identifier] = v.split(':'); return { object_type, identifier }; }), ...(scenario.value ? { scenario: scenario.value } : {}) };
    if (files.length) payload.attachments = files;
    if (!session.value) { session.value = await api('/decision/sessions', { method: 'POST', body: {} }); notifySession(); }
    const sessionId = session.value.id;
    runningSessionId = sessionId;
    activeTaskId.value = isReply ? replyData.taskId : null;
    runningTaskId.value = activeTaskId.value;
    const path = isReply ? `/decision/tasks/${encodeURIComponent(replyData.taskId)}/reply/stream` : `/decision/sessions/${encodeURIComponent(sessionId)}/tasks/stream`;
    controller = new AbortController(); requestSent = true; stickBottom = true;
    await streamDecision(path, payload, (event, data) => {
      if (generation !== requestGeneration || session.value?.id !== sessionId || terminal) return;
      if (event === 'task_started') {
        if (data.session_id !== sessionId || (isReply && data.id !== replyData.taskId)) return;
        activeTaskId.value = data.id; runningTaskId.value = data.id; upsert(data);
        if (!session.value.title_is_manual && session.value.title === '新会话') session.value.title = data.title;
        if (!isReply) { question.value = ''; attachments.value = []; objects.value = []; scenario.value = null; }
        notifySession(); follow(true);
      } else if (['completed','waiting_input','failed'].includes(event)) {
        if (data.id && data.id === activeTaskId.value && data.session_id === sessionId) {
          terminal = data; partial.value = null; upsert(data); notifySession();
        } else if (!data.id) { error.value = data.error || '请求失败'; uncertain.value = true; }
      } else {
        const task = tasks.value.find(t => t.id === activeTaskId.value);
        if (!task || (data.task_id && data.task_id !== task.id)) return;
        if (event === 'round') {
          if (data.round <= (task.round_tools.at(-1)?.round || 0)) return;
          task.round_tools.push(data);
          task.loaded_skills = data.loaded_skills;
        } else if (event === 'tool_started' || event === 'tool') {
          const index = task.tool_calls.findIndex(c => c.tool_call_id === data.tool_call_id && c.round === data.round);
          const call = event === 'tool_started' ? { ...data, status: 'running' } : data;
          if (index < 0) task.tool_calls.push(call);
          else if (event === 'tool') task.tool_calls[index] = call;
          if (data.loaded_skills) task.loaded_skills = data.loaded_skills;
        } else if (event === 'answer_delta') {
          if (data.round !== task.round_tools.at(-1)?.round) return;
          if (!partial.value || partial.value.taskId !== task.id || partial.value.round !== data.round) partial.value = { taskId: task.id, round: data.round, text: '' };
          partial.value.text += data.text;
        } else if (event === 'answer_reset' && partial.value?.taskId === task.id && partial.value.round === data.round) partial.value = null;
      }
      follow();
    }, controller.signal);
  } catch (e) {
    error.value = e.message || '会话连接中断。';
    if (requestSent) { uncertain.value = true; partial.value = null; error.value += ' 请刷新会话查看后端保存状态，不会自动重发问题。'; }
  } finally {
    controller = null; busy.value = false; runningTaskId.value = null;
    // The task may have finished while another session or page was displayed. Refresh once
    // so the saved final state replaces the snapshot read during the switch.
    if (!terminal && runningSessionId && session.value?.id === runningSessionId) loadSession(runningSessionId, true);
    if (terminal && !uncertain.value && !error.value && autoSpeech.value && props.active && !document.hidden && ['waiting_input','completed'].includes(terminal.status)) play(taskTurns(terminal).at(-1), terminal, true);
    follow();
  }
}
async function revealSource(taskId, source) {
  await nextTick();
  const root = [...(messages.value?.querySelectorAll('[data-chat-task]') || [])].find(el => el.dataset.chatTask === taskId);
  const calls = [...(root?.querySelectorAll('.execution-call') || [])];
  // For cross-Task charts, open the legal read in this Task, never a global matching ref.
  const el = calls.find(el => source.read_tool_call_id ? el.dataset.toolCallId === source.read_tool_call_id : el.dataset.resultRef === source.ref);
  if (!el) { error.value = '当前任务未找到该来源的执行记录，请刷新会话后查看。'; return; }
  stickBottom = false;
  const block = el.closest('.execution-block'); if (block) block.open = true;
  el.open = true; await nextTick(); el.scrollIntoView({ behavior: 'smooth', block: 'center' });
}
function offline() { if (busy.value) controller?.abort(); }
onMounted(() => { loadObjects(); window.addEventListener('offline', offline); });
onBeforeUnmount(() => { viewRequest++; requestGeneration++; controller?.abort(); loadController?.abort(); stopSpeech(); window.removeEventListener('offline', offline); });
const scenes = [
  {
    title: "营养智能决策",
    icon: "营",
    description: "日粮组成 · 营养摄入 · 参考目标",
    example:
      "分析PG-001在2026年8月9日至15日的营养摄入，日粮粗蛋白含量是否符合适用参考目标？",
  },
  {
    title: "环控智能决策",
    icon: "环",
    description: "温湿度 · 气体浓度 · 环境趋势",
    example:
      "在高温天气管理场景下，分析A01育肥猪舍2026年8月9日至15日的环境记录。",
  },
  {
    title: "育种智能决策",
    icon: "育",
    description: "繁殖表现 · 同胎次比较 · 选种参考",
    example:
      "比较S001、S002、S003在第2至4胎的繁殖表现，说明记录数量及比较局限。",
  },
  {
    title: "生产智能决策",
    icon: "产",
    description: "生长趋势 · 料肉比 · 出栏估算",
    example:
      "比较PG-001在2026年8月1日末至8日末和8日末至15日末的生产指标，估算达到110kg还需多少天。",
  },
];
</script>
<template>
  <div class="chat-workspace" v-loading="fetching" :class="{ 'is-welcome': !hasMessages }">
    <header class="chat-header"><span>{{ selectedSession?.title || session?.title || '新会话' }}</span><div><el-switch aria-label="自动播报新回复" :model-value="autoSpeech" :disabled="busy || voiceBusy" active-text="自动播报" @change="setAutoSpeech" /><el-button v-if="session?.id || selectedSession?.id" link :disabled="busy || voiceBusy || fetching" @click="loadSession(session?.id || selectedSession.id, true)">刷新会话</el-button></div></header>
    <el-alert v-if="error" class="chat-error" :title="error" type="error" :closable="false" />
    <div ref="messages" class="chat-messages" @scroll="onScroll">
      <div v-if="!hasMessages" class="chat-welcome">
        <DigitalHuman :state="welcomeState" :status-text="voicePhase === 'ready' ? '请确认识别结果' : ''" />
        <h1>你好，我是禾安</h1><p class="muted">从一个养殖问题开始，我们一起找到有依据的答案。</p>
        <div class="chat-suggestions"><button v-for="(s,i) in scenes" :key="s.title" :disabled="inputDisabled" @click="chooseScene(s,i)"><span>{{ s.icon }}</span><strong>{{ s.title }}</strong><small>{{ s.description }}</small></button></div>
      </div>
      <div v-else class="chat-thread">
        <article v-for="entry in entries" :key="entry.task.id" :data-chat-task="entry.task.id" class="chat-task">
          <ChatTurn v-for="turn in entry.turns" :key="turn.key" :turn="turn" :task="entry.task" :active="active"
            :busy="busy && activeTaskId === entry.task.id && turn.last" :locked="busy || fetching" :voice-busy="voiceBusy"
            :can-reply="turn.waiting && !busy && !uncertain" :transient="turn.last && partial?.taskId === entry.task.id ? partial.text : ''"
            :human-state="humanState(turn)" :animated="playingKey === turn.key && speechPhase === 'speaking' || busy && activeTaskId === entry.task.id && turn.last || voiceKey === turn.key && voiceBusy"
            :mouth-open="playingKey === turn.key ? mouthOpen : 0" :speech-phase="playingKey === turn.key ? speechPhase : 'idle'"
            :speech-message="playingKey === turn.key ? speechMessage : ''" :needs-play="playingKey === turn.key && needsPlay"
            @reply="submit" @play="play($event, entry.task)" @stop="stopSpeech" @voice-start="voiceStart" @voice-state="voiceState" @source="revealSource(entry.task.id, $event)" />
        </article>
      </div>
    </div>
    <footer class="chat-composer-wrap">
      <div class="chat-composer">
        <p v-if="blockedTask?.status === 'waiting_input'" class="composer-notice">请先完成上方补充信息，再继续新的问题。</p>
        <p v-else-if="blockedTask?.status === 'running' && !busy || uncertain" class="composer-notice">状态待确认，请刷新会话；不会自动重发问题。</p>
        <el-input v-model="question" type="textarea" :autosize="{ minRows: 2, maxRows: 5 }" resize="none" :disabled="inputDisabled" aria-label="养殖问题" placeholder="输入养殖问题，或继续询问本次会话…" />
        <div class="chat-input-tools">
          <VoiceInput :key="session?.id || 'draft'" :active="active" :disabled="busy || fetching || !!blockedTask || uncertain" @before-start="voiceStart('composer')" @state-change="voiceState($event, 'composer')" @transcript="appendTranscript" />
          <label class="file-button">＋ 附件<input type="file" multiple accept=".csv,.txt" class="hidden" aria-label="临时数据附件" :disabled="inputDisabled" @change="chooseFiles" /></label>
          <details class="object-picker"><summary>关联对象{{ objects.length ? `（${objects.length}）` : '' }}</summary><el-select v-model="objects" multiple collapse-tags filterable :disabled="inputDisabled" :loading="loading" aria-label="关联养殖对象" placeholder="选择猪群、猪舍或种猪"><el-option-group v-for="g in groups" :key="g.label" :label="g.label"><el-option v-for="o in g.items" :key="o.value" :value="o.value" :label="o.label" /></el-option-group></el-select></details>
          <el-button class="chat-send" type="primary" :loading="busy" :disabled="inputDisabled || !question.trim()" @click="submit()">发送</el-button>
        </div>
        <div v-for="(file,i) in attachments" :key="i" class="attachment">{{ file.name }}<el-button link :disabled="inputDisabled" @click="attachments.splice(i,1)">移除</el-button></div>
        <p v-if="objectError" class="voice-error small">{{ objectError }} <el-button link @click="loadObjects">重新加载对象</el-button></p>
      </div>
      <p class="composer-footnote">临时附件仅用于分析，不写入业务档案。语音识别后请确认文字再发送。</p>
    </footer>
  </div>
</template>

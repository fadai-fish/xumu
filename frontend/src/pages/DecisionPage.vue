<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from "vue";
import { api, streamDecision } from "../api";
import DecisionReport from "../components/DecisionReport.vue";
import DecisionCharts from "../components/DecisionCharts.vue";
import ExecutionPanel from "../components/ExecutionPanel.vue";
import DigitalHuman from "../components/DigitalHuman.vue";
import VoiceInput from "../components/VoiceInput.vue";
import { taskSpeech } from "../components/speechText";
import { useSpeechPlayback } from "../composables/useSpeechPlayback";
const props = defineProps({ selectedTask: Object, active: { type: Boolean, default: true } });
const emit = defineEmits(["busy", "task-updated"]);
const question = ref(""),
  objects = ref([]),
  groups = ref([]),
  objectError = ref(""),
  loading = ref(false),
  attachments = ref([]),
  scenario = ref(null);
const task = ref(null),
  busy = ref(false),
  fetching = ref(false),
  error = ref(""),
  disconnected = ref(false),
  reply = ref("");
const voicePhase = ref("idle");
// A tab-scoped preference; remounting for a new decision must not reset it.
function savedAutoSpeech() {
  try { return sessionStorage.getItem("xumu.autoSpeech") === "true"; }
  catch { return false; }
}
const autoSpeech = ref(savedAutoSpeech());
const { phase: speechPhase, mouthOpen, message: speechMessage, needsPlay,
  stop: stopSpeech, speak, resume: resumeSpeech, unlock } = useSpeechPlayback();
const spoken = computed(() => taskSpeech(task.value));
const speechPending = computed(() => ["synthesizing", "speaking"].includes(speechPhase.value));
function setAutoSpeech(value) {
  autoSpeech.value = value;
  try { sessionStorage.setItem("xumu.autoSpeech", String(value)); } catch { /* Storage may be disabled. */ }
  if (value) unlock();
  else stopSpeech();
}
function playSpeech() {
  if (!props.active || busy.value || fetching.value || voiceBusy.value) return;
  if (needsPlay.value) { resumeSpeech(); return; }
  const text = spoken.value.text;
  if (text) speak(text);
}
watch(() => props.active, active => { if (!active) stopSpeech(); });
const voiceBusy = computed(() => ["preparing", "listening", "stopping", "recognizing"].includes(voicePhase.value));
watch(() => busy.value || fetching.value || voiceBusy.value, value => emit("busy", value), { flush: "sync" });
function appendTranscript(text, isReply = false) {
  if (!props.active || busy.value) return;
  const input = isReply ? reply : question;
  input.value = input.value ? `${input.value}\n${text}` : text;
}
let controller,
  viewRequest = 0;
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

const statuses = {
  running: "运行中",
  waiting_input: "等待补充",
  completed: "已完成",
  failed: "失败",
};
const statusText = computed(() =>
  task.value?.limited_conclusion
    ? "有限结论 · 分析未完整完成"
    : statuses[task.value?.status] || "",
);
// A display mapping only; no independent digital-human task lifecycle.
const human = computed(() => {
  if (speechPhase.value === "speaking") return { state: "speaking", text: task.value?.limited_conclusion ? "正在播报有限结论 · 分析受限" : "正在语音播报" };
  if (speechPhase.value === "synthesizing") return { state: "synthesizing", text: task.value?.limited_conclusion ? "正在准备语音 · 分析受限" : "正在准备语音" };
  if (busy.value) return { state: "thinking", text: "正在分析养殖问题" };
  if (voicePhase.value === "listening") return { state: "listening", text: "正在聆听" };
  if (voicePhase.value === "recognizing") return { state: "recognizing", text: "正在识别语音" };
  if (voicePhase.value === "preparing") return { state: "idle", text: "请允许使用麦克风" };
  if (voicePhase.value === "stopping") return { state: "idle", text: "正在准备录音文件" };
  if (voicePhase.value === "ready") return { state: "idle", text: "请确认识别结果" };
  if (voicePhase.value === "error") return { state: "error", text: "语音输入未完成，可重试或输入文字" };
  if (disconnected.value) return { state: "error", text: "连接异常，请刷新任务查看结果" };
  if (error.value) return { state: "error", text: "请求异常，请查看页面提示" };
  if (task.value?.status === "failed") return { state: "error", text: "任务执行异常，请查看错误详情" };
  if (task.value?.limited_conclusion) return { state: "idle", text: "分析受限，仅取得有限结论" };
  if (task.value?.status === "waiting_input") return { state: "waiting", text: "需要您补充信息" };
  if (task.value?.status === "completed") return { state: "finished", text: "分析已完成" };
  if (task.value?.status === "running") return { state: "idle", text: "任务尚未完成，状态待刷新" };
  return { state: "idle", text: "等待您的提问" };
});
function setBusy(value) {
  busy.value = value;
}
async function loadObjects() {
  loading.value = true;
  objectError.value = "";
  try {
    const lists = await Promise.all(
      ["pig_batches", "pig_houses", "breeding_pigs"].map((t) => api(`/${t}`)),
    );
    groups.value = lists.map((r, i) => ({
      label: ["猪群", "猪舍", "种猪"][i],
      items: r.items.map((o) => ({
        value: `${["batch", "house", "pig"][i]}:${o[["batch_id", "house_id", "pig_id"][i]]}`,
        label: `${o[["batch_id", "house_id", "pig_id"][i]]} · ${o.name || o.breed}`,
      })),
    }));
  } catch (e) {
    objectError.value = e.message;
  } finally {
    loading.value = false;
  }
}
async function loadTask(id, force = false) {
  if (!id || busy.value || voiceBusy.value || (!force && task.value?.id === id)) return;
  stopSpeech();
  voicePhase.value = "idle";
  const request = ++viewRequest;
  fetching.value = true;

  error.value = "";
  disconnected.value = false;
  try {
    const result = await api(`/decision/tasks/${encodeURIComponent(id)}`);
    if (request === viewRequest) {
      task.value = result;
      reply.value = "";
      attachments.value = [];
    }
  } catch (e) {
    if (request === viewRequest) {
      task.value = null;
      error.value = e.message;
    }
  } finally {
    if (request === viewRequest) {
      fetching.value = false;

    }
  }
}
watch(
  () => props.selectedTask?.id,
  (id) => loadTask(id),
  { immediate: true },
);
function offline() {
  if (busy.value && controller) controller.abort(new Error("网络已断开，决策连接中断。"));
}
onMounted(() => { loadObjects(); window.addEventListener("offline", offline); });
onBeforeUnmount(() => {
  viewRequest++;
  window.removeEventListener("offline", offline);
  controller?.abort();
});
function chooseScene(s, index) {
  question.value = s.example;
  scenario.value = ["nutrition", "environment", "breeding", "production"][
    index
  ];
}
function chooseFiles(event) {
  attachments.value = Array.from(event.target.files || []);
  event.target.value = "";
}
async function readFiles() {
  return Promise.all(
    attachments.value.map(async (file) => {
      if (!/\.(csv|txt)$/i.test(file.name))
        throw new Error("临时附件仅支持CSV和TXT。");
      if (file.size > 200000)
        throw new Error(`${file.name} 超过200KB，请缩小附件。`);
      let content;
      try {
        content = new TextDecoder("utf-8", { fatal: true }).decode(
          await file.arrayBuffer(),
        );
      } catch {
        throw new Error(`${file.name} 须使用UTF-8编码。`);
      }
      return { filename: file.name, content };
    }),
  );
}
async function submit(isReply = false) {
  if (busy.value || fetching.value || voiceBusy.value) return;
  stopSpeech();
  if (autoSpeech.value) unlock();
  voicePhase.value = "idle";
  const text = (isReply ? reply.value : question.value).trim();
  if (!text) {
    error.value = "请填写问题或补充说明。";
    return;
  }
  setBusy(true);
  if (isReply && task.value) task.value = { ...task.value, presentation: null, presentation_error: null };
  error.value = "";
  disconnected.value = false;
  let started = false, terminal = null;
  try {
    const files = await readFiles();
    const payload = isReply
      ? { answer: text }
      : {
          question: text,
          objects: objects.value.map((value) => {
            const split = value.indexOf(":");
            return {
              object_type: value.slice(0, split),
              identifier: value.slice(split + 1),
            };
          }),
          ...(scenario.value ? { scenario: scenario.value } : {}),
        };
    if (files.length) payload.attachments = files;
    const path = isReply
      ? `/decision/tasks/${encodeURIComponent(task.value.id)}/reply/stream`
      : "/decision/tasks/stream";
    controller = new AbortController();
    await streamDecision(
      path,
      payload,
      (event, data) => {
        if (event === "task_started") {
          started = true;
          task.value = data;
          reply.value = "";
          attachments.value = [];
          emit("task-updated", data);
        } else if (event === "round" && task.value) {
          task.value.round_tools.push(data);
          task.value.loaded_skills = data.loaded_skills;
        } else if (event === "tool" && task.value) {
          if (
            !task.value.tool_calls.some(
              (c) => c.tool_call_id === data.tool_call_id,
            )
          )
            task.value.tool_calls.push(data);
          task.value.loaded_skills = data.loaded_skills;
        } else if (["completed", "waiting_input", "failed"].includes(event)) {
          if (data.id) {
            if (!terminal) terminal = data;
            task.value = data;
            emit("task-updated", data);
          } else {
            error.value = data.error || "任务请求失败";
          }
        }
      },
      controller.signal,
    );
  } catch (e) {
    error.value = e.message || "决策连接中断。";
    if (started) {
      disconnected.value = true;
      error.value += " 请刷新历史查看已保存结果，不会自动重发问题。";
    }
  } finally {
    controller = null;
    setBusy(false);
    // Only a terminal event from this actual submission can autoplay. History never enters here.
    if (terminal && !disconnected.value && !error.value && autoSpeech.value && props.active && !document.hidden &&
        ["waiting_input", "completed"].includes(terminal.status)) {
      const text = taskSpeech(terminal).text;
      if (text) speak(text, true);
    }
  }
}
const conversation = computed(() => {
  if (!task.value) return [];
  const inputs = task.value.user_inputs?.length
    ? task.value.user_inputs
    : [{ text: task.value.question, context: {} }];
  const asks = (task.value.tool_calls || [])
    .map((c, index) => ({ ...c, index }))
    .filter((c) => c.name === "ask_user" && c.status === "success");
  const items = [];
  inputs.forEach((input, index) => {
    items.push({
      type: "user",
      text: input.text,
      attachments: input.context?.attachments || [],
      index,
    });
    const start = input.tool_call_offset,
      next = inputs[index + 1]?.tool_call_offset;
    const questions =
      start == null
        ? asks[index]
          ? [asks[index]]
          : []
        : asks.filter(
            (c) => c.index >= start && (next == null || c.index < next),
          );
    for (const q of questions)
      items.push({
        type: "question",
        text: q.result.question,
        index: q.tool_call_id,
      });
  });
  return items;
});
</script>
<template>
  <div
    v-loading="fetching"
    :class="task ? 'decision-workspace' : 'decision-home'"
  >
    <el-alert
      v-if="error"
      :title="error"
      type="error"
      :closable="false"
      class="feedback"
    />
    <el-button
      v-if="error && selectedTask?.id && !task"
      @click="loadTask(selectedTask.id, true)"
      >重新加载任务</el-button
    >
    <template v-if="!task">
      <div class="human-home-layout">
        <aside class="human-welcome">
          <DigitalHuman :state="human.state" :status-text="human.text" :mouth-open="mouthOpen" />
          <div class="speech-controls home-speech-controls">
            <el-switch aria-label="自动播报新回复" :model-value="autoSpeech" :disabled="busy || voiceBusy" @change="setAutoSpeech" active-text="自动播报新回复" />
            <p class="muted small">开启后播报新的追问与结论</p>
          </div>
          <p class="human-greeting">您好，我是您的养殖决策助手。<br />您可以向我咨询营养、环控、育种和生产方面的问题。</p>
        </aside>
        <div class="human-home-content">
          <div class="home-introduction"><span class="eyebrow">养殖问题 · 专业分析</span><h1>从您的养殖问题开始</h1><p>选择一个场景，或直接输入问题。</p></div>
      <div class="scene-grid">
        <button
          v-for="(s, i) in scenes"
          :key="s.title"
          class="scene-card"
          :disabled="busy || voiceBusy"
          @click="chooseScene(s, i)"
        >
          <span class="scene-icon">{{ s.icon }}</span>
          <div>
            <h3>{{ s.title }}</h3>
            <p>{{ s.description }}</p>
          </div>
          <span class="scene-arrow">↗</span>
        </button>
      </div>
      <section class="composer">
        <VoiceInput :disabled="busy || fetching" :active="active" @before-start="stopSpeech()" @state-change="voicePhase = $event" @transcript="appendTranscript($event)" />
        <el-input
          v-model="question"
          :disabled="busy || voiceBusy"
          type="textarea"
          :rows="4"
          resize="vertical"
          aria-label="养殖问题"
          placeholder="描述养殖问题，可关联档案或提供临时数据…"
        />
        <div class="composer-controls">
          <el-select
            v-model="objects"
            :disabled="busy || voiceBusy"
            multiple
            collapse-tags
            :max-collapse-tags="2"
            filterable
            :loading="loading"
            aria-label="关联养殖对象"
            placeholder="关联猪群、猪舍或多个种猪（可选）"
            style="flex: 1; min-width: 260px"
            ><el-option-group
              v-for="group in groups"
              :key="group.label"
              :label="group.label"
              ><el-option
                v-for="o in group.items"
                :key="o.value"
                :value="o.value"
                :label="o.label" /></el-option-group></el-select
          ><label class="file-button"
            >＋ 临时附件<input
              type="file"
              multiple
              class="hidden"
              :disabled="busy || voiceBusy"
              accept=".csv,.txt"
              aria-label="临时数据附件"
              @change="chooseFiles" /></label
          ><el-button
            type="primary"
            :loading="busy"
            :disabled="!question.trim() || voiceBusy"
            @click="submit(false)"
            >{{ busy ? "正在创建任务…" : "发送问题" }}</el-button
          >
        </div>
        <div v-for="(file, i) in attachments" :key="i" class="attachment">
          {{ file.name
          }}<el-button link :disabled="busy || voiceBusy" @click="attachments.splice(i, 1)"
            >移除</el-button
          >
        </div>
        <el-alert
          v-if="objectError"
          :title="objectError"
          type="error"
          :closable="false"
        /><el-button v-if="objectError" link @click="loadObjects"
          >重新加载对象</el-button
        >
      </section>
      <p class="decision-note">
        可直接提出跨领域问题。临时CSV /
        TXT仅用于当前分析，不写入养殖档案与记录。
      </p>
        </div>
      </div>
    </template>
    <template v-else>
      <div class="task-heading">
        <DigitalHuman compact :state="human.state" :status-text="human.text" :mouth-open="mouthOpen" />
        <div class="task-title">
          <span class="eyebrow">INTELLIGENT DECISION</span>
          <h1>智能决策</h1>
          <p class="muted small">
            任务 {{ task.id }} · 创建 {{ task.created_at?.replace("T", " ") }} ·
            更新 {{ task.updated_at?.replace("T", " ") }}
          </p>
        </div>
        <el-tag
          :type="
            task.status === 'failed'
              ? 'danger'
              : task.limited_conclusion || task.status === 'waiting_input'
                ? 'warning'
                : task.status === 'completed'
                  ? 'success'
                  : 'info'
          "
          size="large"
          data-testid="task-status"
          >{{ statusText }}</el-tag
        ><el-button v-if="!busy" :disabled="voiceBusy" @click="loadTask(task.id, true)"
          >刷新任务</el-button
        >
      </div>
      <div class="speech-controls" :data-phase="speechPhase">
        <el-switch aria-label="自动播报新回复" :model-value="autoSpeech" :disabled="busy || voiceBusy" @change="setAutoSpeech" active-text="自动播报新回复" />
        <el-button :disabled="!spoken.text || busy || fetching || voiceBusy || speechPending" @click="playSpeech()">{{ needsPlay ? '点击播放语音' : '播放 / 重新播报' }}</el-button>
        <el-button v-if="speechPending || needsPlay" @click="stopSpeech()">停止播报</el-button>
        <span class="speech-message" :class="{ 'voice-error': speechPhase === 'error' }" role="status">{{ speechMessage || spoken.note }}</span>
      </div>
      <el-alert
        v-if="task.limited_conclusion"
        type="warning"
        title="工具调用达到上限，当前报告仅为有限结论，不代表完整分析成功。"
        :closable="false"
        class="feedback"
      />
      <el-alert
        v-if="task.status === 'failed'"
        type="error"
        :title="task.error || '任务执行失败'"
        description="可查看已取得的结果；重新分析请新建决策。"
        :closable="false"
        class="feedback"
      />
      <el-alert
        v-if="task.status === 'running'"
        type="info"
        :title="
          busy
            ? 'Agent正在分析，右侧展示实际执行事件。'
            : task.status_note || '尚无最终状态，请刷新任务查看已保存结果。'
        "
        :closable="false"
        class="feedback"
      />
      <div class="decision-columns">
        <div class="decision-main">
          <section class="conversation">
            <div
              v-for="(item, index) in conversation"
              :key="index"
              :class="['conversation-message', item.type]"
            >
              <strong>{{
                item.type === "user"
                  ? item.index === 0
                    ? "用户问题"
                    : "用户补充"
                  : "需要补充的信息"
              }}</strong>
              <p>{{ item.text }}</p>
              <details
                v-for="(file, i) in item.attachments"
                :key="i"
                class="conversation-attachment"
              >
                <summary>附件 · {{ file.filename }}</summary>
                <pre class="snippet">{{ file.content }}</pre>
              </details>
            </div>
          </section>
          <section
            v-if="task.status === 'waiting_input' && !busy && !disconnected"
            class="panel reply-panel"
          >
            <h3>补充后继续原任务</h3>
            <p>{{ task.pending_question?.question }}</p>
            <VoiceInput :key="task.id" :disabled="busy || fetching" :active="active" @before-start="stopSpeech()" @state-change="voicePhase = $event" @transcript="appendTranscript($event, true)" />
            <el-input
              v-model="reply"
              type="textarea"
              :rows="3"
              aria-label="补充回答"
              placeholder="补充必要信息，也可明确修改分析条件…"
            />
            <div class="composer-controls">
              <label class="file-button"
                >＋ 补充附件<input
                  type="file"
                  multiple
                  class="hidden"
                  accept=".csv,.txt"
                  aria-label="补充数据附件"
                  @change="chooseFiles" /></label
              ><el-button
                type="primary"
                :disabled="!reply.trim() || voiceBusy"
                @click="submit(true)"
                >提交补充并继续</el-button
              >
            </div>
            <div v-for="(file, i) in attachments" :key="i" class="attachment">
              {{ file.name
              }}<el-button link @click="attachments.splice(i, 1)"
                >移除</el-button
              >
            </div>
          </section>
          <DecisionCharts :task="task" :active="active">
            <DecisionReport v-if="task.report" :key="task.id + task.updated_at" :report="task.report" :citations="task.citations" />
          </DecisionCharts>
        </div>
        <ExecutionPanel :task="task" :busy="busy" />
      </div>
    </template>
  </div>
</template>

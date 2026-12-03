<script setup>
import { computed, ref } from 'vue';
import DigitalHuman from './DigitalHuman.vue';
import DecisionReport from './DecisionReport.vue';
import DecisionCharts from './DecisionCharts.vue';
import ExecutionPanel from './ExecutionPanel.vue';
import VoiceInput from './VoiceInput.vue';
const props = defineProps({ turn: Object, task: Object, active: Boolean, busy: Boolean, locked: Boolean,
  voiceBusy: Boolean, canReply: Boolean, transient: String, humanState: { type: String, default: 'idle' },
  animated: Boolean, mouthOpen: Number, speechPhase: String, speechMessage: String, needsPlay: Boolean });
const emit = defineEmits(['reply', 'play', 'stop', 'voice-start', 'voice-state', 'source']);
const reply = ref(''), attachments = ref([]);
const playable = computed(() => !!props.turn.question || (!!props.turn.report && props.task.status === 'completed'));
function append(text) { reply.value = reply.value ? `${reply.value}\n${text}` : text; }
function files(event) { attachments.value = Array.from(event.target.files || []); event.target.value = ''; }
</script>
<template>
  <section class="chat-turn" :data-turn-key="turn.key">
    <div class="chat-user"><div class="user-bubble"><p>{{ turn.input.text }}</p>
      <div v-if="turn.input.context?.objects?.length" class="small">关联对象：{{ turn.input.context.objects.map(o => o.identifier).join('、') }}</div>
      <div v-for="(file, i) in turn.input.context?.attachments || []" :key="i" class="user-attachment">附件 · {{ file.filename }} <small>{{ file.rows ? `${file.rows.length}行` : `${file.content?.length || 0}字符` }}</small></div>
    </div></div>
    <div class="chat-assistant">
      <DigitalHuman avatar :still="!animated" :state="humanState" :mouth-open="mouthOpen || 0" />
      <div class="assistant-content">
        <div class="assistant-name">禾安 <small v-if="busy">正在分析</small><small v-else-if="turn.status === 'answered'">已收到补充</small></div>
        <ExecutionPanel :task="turn.trace" :busy="busy" :status="turn.status" />
        <div v-if="turn.question" class="clarification-card" :class="{ answered: !canReply }">
          <strong>{{ canReply ? '需要补充信息' : '补充信息' }}</strong>
          <DecisionReport chat :report="turn.question" />
          <template v-if="canReply">
            <el-input v-model="reply" aria-label="补充回答" type="textarea" :autosize="{ minRows: 2, maxRows: 6 }" :disabled="locked || voiceBusy" placeholder="补充必要信息后，继续本次分析…" />
            <div class="reply-actions"><VoiceInput :disabled="locked" :active="active" @before-start="emit('voice-start', turn.key)" @state-change="emit('voice-state', $event, turn.key)" @transcript="append" />
              <label class="file-button">＋ 附件<input class="hidden" type="file" multiple accept=".csv,.txt" aria-label="补充数据附件" :disabled="locked || voiceBusy" @change="files" /></label>
              <el-button type="primary" :disabled="!reply.trim() || locked || voiceBusy" @click="emit('reply', { answer: reply, files: attachments, taskId: task.id })">提交并继续</el-button></div>
            <div v-for="(file,i) in attachments" :key="i" class="attachment">{{ file.name }}<el-button link :disabled="locked || voiceBusy" @click="attachments.splice(i,1)">移除</el-button></div>
          </template>
          <small v-else class="muted">{{ turn.status === 'answered' ? '已补充 · 历史问题只读' : '已保存的追问' }}</small>
        </div>
        <div v-if="transient" class="provisional-answer"><DecisionReport chat :report="transient" /></div>
        <template v-if="turn.last">
          <p v-if="task.limited_conclusion" class="chat-notice">分析受限：以下仅为已取得结果的有限结论。</p>
          <p v-if="task.status === 'failed'" role="alert" class="chat-failure">{{ task.error || '任务执行失败' }} 可在下方继续提出新问题。</p>
          <p v-else-if="task.status === 'running' && !busy" class="chat-notice">{{ task.status_note || '任务尚未完成，请刷新会话查看已保存状态。不会自动重发问题。' }}</p>
          <DecisionReport v-if="turn.report && !transient" chat :report="turn.report" :citations="task.citations || []" />
          <DecisionCharts :task="task" :active="active" @source="emit('source', $event)" />
        </template>
        <div v-if="playable" class="message-actions">
          <el-button link :disabled="locked || voiceBusy || ['speaking','synthesizing'].includes(speechPhase)" @click="emit('play', turn)">{{ needsPlay ? '点击播放语音' : '播放 / 重新播报' }}</el-button>
          <el-button v-if="['speaking','synthesizing'].includes(speechPhase) || needsPlay" link @click="emit('stop')">停止播报</el-button>
          <span v-if="speechMessage" class="small muted" role="status">{{ speechMessage }}</span>
        </div>
      </div>
    </div>
  </section>
</template>

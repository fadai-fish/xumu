<script setup>
import { onMounted, ref } from "vue";
import { api } from "./api";
import DecisionPage from "./pages/DecisionPage.vue";
import FarmDataPage from "./pages/FarmDataPage.vue";
import KnowledgePage from "./pages/KnowledgePage.vue";
const page = ref("decision"),
  history = ref([]),
  historyError = ref(""),
  historyLoading = ref(false),
  selectedTask = ref(null),
  draft = ref(0),
  decisionBusy = ref(false);
const nav = [
  { key: "decision", title: "智能决策", icon: "◈" },
  { key: "farm", title: "养殖数据管理", icon: "▤" },
  { key: "knowledge", title: "畜牧知识管理", icon: "▧" },
];
const statuses = {
  running: "运行中",
  waiting_input: "等待补充",
  completed: "已完成",
  failed: "失败",
};
async function loadHistory() {
  historyLoading.value = true;
  historyError.value = "";
  try {
    history.value = (await api("/decision/tasks")).items;
  } catch (e) {
    historyError.value = e.message;
  } finally {
    historyLoading.value = false;
  }
}
function taskUpdated(task) {
  selectedTask.value = { id: task.id, title: task.title, status: task.status };
  loadHistory();
}
function newDecision() {
  if (decisionBusy.value) return;
  selectedTask.value = null;
  draft.value++;
  page.value = "decision";
}
onMounted(loadHistory);
</script>
<template>
  <header class="app-header">
    <div class="brand-mark">禾</div>
    <strong
      >大模型驱动的生猪养殖数字人交互式辅助决策系统
      <span class="version">V1.0</span></strong
    ><span class="demo-badge">模拟数据</span
    ><span class="business-date">业务截止日 2026-08-15</span>
  </header>
  <aside class="sidebar">
    <el-button
      class="new-decision"
      :disabled="decisionBusy"
      type="primary"
      @click="newDecision"
      >＋ 新建决策</el-button
    >
    <nav>
      <button
        v-for="n in nav"
        :key="n.key"
        :disabled="decisionBusy"
        :class="{ active: page === n.key }"
        @click="page = n.key"
      >
        <span>{{ n.icon }}</span
        >{{ n.title }}
      </button>
    </nav>
    <div class="history-heading">
      <span>历史决策</span
      ><el-button link :loading="historyLoading" @click="loadHistory"
        >刷新</el-button
      >
    </div>
    <p v-if="historyError" class="sidebar-error">{{ historyError }}</p>
    <div v-else-if="!history.length && !historyLoading" class="history-empty">
      暂无历史决策<br /><small>已保存的任务将在这里显示</small>
    </div>
    <button
      v-for="task in history"
      :key="task.id"
      class="history-item"
      :disabled="decisionBusy"
      :class="{ selected: selectedTask?.id === task.id }"
      @click="
        selectedTask = task;
        page = 'decision';
      "
    >
      <span>{{ task.title }}</span
      ><small>{{ statuses[task.status] || task.status }}</small>
    </button>
    <div class="sidebar-footer">
      <span class="status-dot"></span> 本机单用户工作空间<br /><small
        >生猪养殖 · 数字人交互式辅助决策</small
      >
    </div>
  </aside>
  <main class="main-content">
    <DecisionPage
      v-show="page === 'decision'"
      :key="draft"
      :selected-task="selectedTask"
      :active="page === 'decision'"
      @busy="decisionBusy = $event"
      @task-updated="taskUpdated"
    /><FarmDataPage v-if="page === 'farm'" /><KnowledgePage
      v-if="page === 'knowledge'"
    />
  </main>
</template>

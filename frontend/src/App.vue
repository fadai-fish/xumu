<script setup>
import { onMounted, onBeforeUnmount, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { api } from "./api";
import DecisionPage from "./pages/DecisionPage.vue";
import FarmDataPage from "./pages/FarmDataPage.vue";
import KnowledgePage from "./pages/KnowledgePage.vue";
const page = ref("decision"), history = ref([]), historyError = ref(""), historyLoading = ref(false),
  selectedSession = ref(null), decisionBusy = ref(false), managing = ref(false), query = ref(""), total = ref(0);
const nav = [{ key: "decision", title: "智能决策", icon: "◈" }, { key: "farm", title: "养殖数据管理", icon: "▤" }, { key: "knowledge", title: "畜牧知识管理", icon: "▧" }];
let historyRequest = 0, searchTimer;
function selectSession(session) {
  if (decisionBusy.value || managing.value) return;
  selectedSession.value = session;
  page.value = "decision";
  remember(session?.id);
}
function remember(id) {
  try { if (id) sessionStorage.setItem("xumu.session", id); else sessionStorage.removeItem("xumu.session"); } catch { /* Optional persistence. */ }
}
async function loadHistory(more = false) {
  const request = ++historyRequest;
  historyLoading.value = true; historyError.value = "";
  try {
    const data = await api("/decision/sessions", { params: { q: query.value, limit: 50, offset: more ? history.value.length : 0 } });
    if (request === historyRequest) { history.value = more ? [...history.value, ...data.items] : data.items; total.value = data.total; }
  } catch (e) { if (request === historyRequest) historyError.value = e.message; }
  finally { if (request === historyRequest) historyLoading.value = false; }
}
function search() { clearTimeout(searchTimer); searchTimer = setTimeout(() => loadHistory(), 250); }
function sessionUpdated(session) {
  selectedSession.value = { id: session.id, title: session.title };
  remember(session.id); loadHistory();
}
async function newSession() {
  if (decisionBusy.value || managing.value) return;
  managing.value = true; historyError.value = "";
  try {
    const session = await api("/decision/sessions", { method: "POST", body: {} });
    selectedSession.value = session; remember(session.id); page.value = "decision"; loadHistory();
  } catch (e) { historyError.value = e.message; }
  finally { managing.value = false; }
}
async function rename(session) {
  if (decisionBusy.value || managing.value) return;
  managing.value = true;
  try {
    const { value } = await ElMessageBox.prompt("请输入会话标题", "重命名会话", { inputValue: session.title, inputValidator: v => !!v?.trim() && v.trim().length <= 80 || "标题须为1～80个字符", confirmButtonText: "保存", cancelButtonText: "取消" });
    const updated = await api(`/decision/sessions/${session.id}`, { method: "PATCH", body: { title: value.trim() } });
    if (selectedSession.value?.id === session.id) selectedSession.value = updated;
    loadHistory();
  } catch (e) { if (e !== "cancel" && e !== "close") historyError.value = e.message; }
  finally { managing.value = false; }
}
async function remove(session) {
  if (decisionBusy.value || managing.value) return;
  managing.value = true;
  try {
    await ElMessageBox.confirm(`删除“${session.title}”及其中全部对话和分析结果？此操作不可恢复。`, "删除会话", { type: "warning", confirmButtonText: "确认删除", cancelButtonText: "取消" });
    await api(`/decision/sessions/${session.id}`, { method: "DELETE" });
    if (selectedSession.value?.id === session.id) { selectedSession.value = null; remember(null); }
    loadHistory();
  } catch (e) { if (e !== "cancel" && e !== "close") historyError.value = e.message; }
  finally { managing.value = false; }
}
onMounted(() => { try { const id = sessionStorage.getItem("xumu.session"); if (id) selectedSession.value = { id }; } catch { /* Optional persistence. */ } loadHistory(); });
onBeforeUnmount(() => { historyRequest++; clearTimeout(searchTimer); });
</script>
<template>
  <header class="app-header"><div class="brand-mark">禾</div><strong>大模型驱动的生猪养殖数字人交互式辅助决策系统 <span class="version">V1.0</span></strong><span class="demo-badge">模拟数据</span><span class="business-date">业务截止日 2026-08-15</span></header>
  <aside class="sidebar">
    <el-button class="new-decision" :disabled="decisionBusy || managing" type="primary" @click="newSession">＋ 新建会话</el-button>
    <nav><button v-for="n in nav" :key="n.key" :disabled="decisionBusy || managing" :class="{ active: page === n.key }" @click="page = n.key"><span>{{ n.icon }}</span>{{ n.title }}</button></nav>
    <div class="history-heading"><span>历史会话</span><el-button link :loading="historyLoading" @click="loadHistory()">刷新</el-button></div>
    <el-input v-model="query" aria-label="搜索历史会话" placeholder="搜索会话标题" clearable @input="search" />
    <p v-if="historyError" class="sidebar-error" role="alert">{{ historyError }}</p>
    <div v-if="!history.length && !historyLoading" class="history-empty">{{ query ? '没有匹配的会话' : '暂无历史会话' }}</div>
    <div class="session-history">
      <div v-for="session in history" :key="session.id" class="session-row" :class="{ selected: selectedSession?.id === session.id }">
        <button class="session-select" :title="session.title" :disabled="decisionBusy || managing" @click="selectSession(session)"><span>{{ session.title }}</span><small>{{ session.updated_at?.slice(0,16).replace('T',' ') }}</small></button>
        <el-dropdown trigger="click" :disabled="decisionBusy || managing" @command="command => command === 'rename' ? rename(session) : remove(session)">
          <button class="session-menu" :aria-label="`管理会话：${session.title}`" :disabled="decisionBusy || managing">···</button>
          <template #dropdown><el-dropdown-menu><el-dropdown-item command="rename">重命名</el-dropdown-item><el-dropdown-item command="delete">删除会话</el-dropdown-item></el-dropdown-menu></template>
        </el-dropdown>
      </div>
      <el-button v-if="history.length < total" link :loading="historyLoading" @click="loadHistory(true)">加载更多会话</el-button>
    </div>
    <div class="sidebar-footer"><span class="status-dot"></span> 本机单用户工作空间<br /><small>生猪养殖 · 数字人交互式辅助决策</small></div>
  </aside>
  <main class="main-content" :class="{ 'chat-main': page === 'decision' }">
    <DecisionPage v-show="page === 'decision'" :selected-session="selectedSession" :active="page === 'decision'" @busy="decisionBusy = $event" @session-updated="sessionUpdated" />
    <FarmDataPage v-if="page === 'farm'" /><KnowledgePage v-if="page === 'knowledge'" />
  </main>
</template>

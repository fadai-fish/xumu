<script setup>
import { computed, nextTick, ref, watch } from "vue";
import { domains } from "../fields";
const props = defineProps({ task: Object, busy: Boolean, status: String });
const expanded = ref(false), scroller = ref(null);
const metadata = name => props.task.skill_catalog?.find(s => s.name === name) || props.task.tool_calls?.find(c => c.name === 'load_skill' && c.status === 'success' && c.result?.name === name)?.result;
const label = name => domains.find(d => d.value === name)?.label || name;
const statusNames = { success: '成功', error: '失败', skipped: '未执行', running: '正在执行' };
const names = { get_session_result: '读取历史分析结果', set_result_presentation: '生成数据图表', get_database_schema: '读取数据库结构', execute_readonly_sql: '查询业务记录', load_skill: '加载Skill', find_objects: '识别养殖对象', get_object_details: '读取对象档案', search_knowledge: '检索专业知识', query_reference_standards: '匹配参考标准', ask_user: '请求用户补充', analyze_nutrition: '分析营养摄入', analyze_temporary_nutrition: '历史临时日粮分析（已停用）', analyze_environment: '分析环境记录', compare_reproduction: '比较繁殖表现', analyze_growth: '分析生产记录', compare_growth_periods: '比较生产周期', estimate_market_days: '估算出栏时间' };
const summary = computed(() => props.busy ? '分析中' : ({ completed: '已完成', waiting_input: '等待补充', failed: '执行失败', answered: '已补充', running: '尚未完成 · 请刷新会话' }[props.status || props.task.status] || '已保存'));
const timeline = computed(() => {
  const items = (props.task.round_tools || []).map(r => ({ kind: 'round', round: r.round, value: r, key: `round-${r.round}` }));
  (props.task.tool_calls || []).forEach((c, i) => items.push({ kind: 'tool', round: c.round || 0, value: c, key: c.tool_call_id || `tool-${i}`, order: i }));
  return items.sort((a,b) => a.round - b.round || (a.kind === b.kind ? (a.order || 0) - (b.order || 0) : a.kind === 'round' ? -1 : 1));
});
function detail(call) {
  const args = typeof call.arguments === 'object' && call.arguments || {};
  return [args.name, args.keyword, args.identifier, args.batch_id, args.house_id, args.start && args.end ? `${args.start} → ${args.end}` : ''].filter(Boolean).join(' · ');
}
watch(() => props.busy, value => { expanded.value = value; }, { immediate: true });
watch(() => timeline.value.map(e => `${e.key}:${e.value.status || ''}`).join('|'), async () => {
  if (props.busy) { await nextTick(); if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight; }
});
</script>
<template>
  <details class="execution-block" :open="expanded" @toggle="expanded = $event.target.open">
    <summary class="execution-heading"><span>执行过程 <small>{{ task.tool_calls?.length || 0 }}次工具调用</small></span><span :class="{ 'voice-error': status === 'failed' }">{{ summary }}</span></summary>
    <div ref="scroller" class="execution-scroll">
      <p v-if="task.compatibility_note" class="small muted">{{ task.compatibility_note }}</p>
      <details v-if="task.skill_errors?.length"><summary>Skill目录校验提示</summary><p v-for="(issue, i) in task.skill_errors" :key="i">{{ issue.directory }}：{{ issue.error }}</p></details>
      <div class="execution-timeline">
        <template v-for="entry in timeline" :key="entry.key">
          <details v-if="entry.kind === 'round'" class="round-entry">
            <summary>第{{ entry.round }}轮模型请求 <small>{{ entry.value.final_only ? '仅生成有限结论' : '查看本轮开放工具' }}</small></summary>
            <p>已加载：{{ entry.value.loaded_skills?.map(label).join('、') || '无' }}</p>
            <ul><li v-for="name in entry.value.available_tools || []" :key="name">{{ name }}</li></ul>
            <p v-if="!entry.value.available_tools?.length">本轮不开放工具</p>
          </details>
          <details v-else class="execution-call" :data-result-ref="entry.value.result_ref" :data-tool-call-id="entry.value.tool_call_id">
            <summary><span>{{ names[entry.value.name] || entry.value.name }}<small>{{ detail(entry.value) || entry.value.name }} · 第{{ entry.round }}轮</small></span><el-tag size="small" :type="entry.value.status === 'success' ? 'success' : entry.value.status === 'error' ? 'danger' : 'info'">{{ statusNames[entry.value.status] || entry.value.status }}</el-tag></summary>
            <p v-if="entry.value.result_ref" class="small muted">结果引用：{{ entry.value.result_ref }}</p>
            <template v-if="entry.value.status !== 'running'"><h4>输入参数</h4><pre>{{ JSON.stringify(entry.value.arguments, null, 2) }}</pre><h4>执行结果</h4><pre>{{ JSON.stringify(entry.value.result, null, 2) }}</pre></template>
            <p v-else class="muted small">后端已开始执行，等待真实返回结果。</p>
          </details>
        </template>
      </div>
      <p v-if="!timeline.length" class="muted small">暂无保存的执行记录。</p>
      <details v-if="task.loaded_skills?.length" class="skill-details"><summary>已加载Skill（{{ task.loaded_skills.length }}）</summary><p v-for="name in task.loaded_skills" :key="name"><strong>{{ label(name) }}</strong> · {{ metadata(name)?.description || '' }}</p></details>
    </div>
  </details>
</template>

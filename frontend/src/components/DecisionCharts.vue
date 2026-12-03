<script setup>
import { computed, ref, watch } from 'vue';
import ResultChart from './ResultChart.vue';
const props = defineProps({ task: Object, active: { type: Boolean, default: true } });
const items = computed(() => props.task?.presentation?.items || []);
const metrics = computed(() => items.value.filter(i => i.type === 'metric'));
const dataItems = computed(() => items.value.filter(i => i.type !== 'metric'));
const page = ref(1), pageSize = 10;
watch(() => props.task?.presentation, () => { page.value = 1; });
const fmt = value => value == null ? '—' : typeof value === 'number'
  ? new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 3 }).format(value) : String(value);
function scope(item) {
  const c = item.row_context;
  const objects = c ? [c.batch_id, c.house_id, c.pig_id].filter(Boolean).join(' · ') : '';
  const p = item.scope?.period || [];
  const period = p.every(Boolean) && p.length === 2 ? `${p[0]} → ${p[1]}` : item.scope?.temporary ? '用户临时数据' : '范围详见数据来源';
  return [objects, period].filter(Boolean).join(' · ');
}
function reveal(source) {
  const el = [...document.querySelectorAll('.execution-call')].find(el => el.dataset.resultRef === source.ref || (source.read_tool_call_id && el.dataset.toolCallId === source.read_tool_call_id));
  if (el) { el.open = true; el.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }
}
function rows(item) { return item.rows.slice((page.value - 1) * pageSize, page.value * pageSize); }
</script>
<template>
  <p v-if="task?.presentation_error" class="table-note" role="alert">{{ task.presentation_error }}</p>
  <section v-if="items.length" class="dynamic-results" aria-label="智能体动态展示">
    <div v-if="metrics.length" class="metric-cards dynamic-metrics">
      <article v-for="(item, index) in metrics" :key="index" class="metric-card">
        <span>{{ item.title }}</span><strong>{{ fmt(item.value) }} <small>{{ item.unit || '单位未确认' }}</small></strong>
        <small>{{ scope(item) }}</small>
        <details class="presentation-sources"><summary>数据来源与限制</summary>
          <p v-for="(note, i) in item.notes" :key="i">{{ note }}</p>
          <button v-for="s in item.sources" :key="s.ref + s.dataset" type="button" class="source-button" @click="reveal(s)">{{ s.ref }} · {{ s.dataset }} · 查看原始调用</button>
        </details>
      </article>
    </div>
    <div class="dynamic-grid">
      <article v-for="(item, index) in dataItems" :key="`${task.id}-${index}`" class="panel dynamic-item" :class="{ 'dynamic-table': item.type === 'table' }">
        <h3>{{ item.title }}</h3><p class="muted small">{{ scope(item) }}</p>
        <template v-if="item.type === 'table'">
          <div class="dynamic-table-scroll"><table>
            <thead><tr><th v-for="(field, col) in item.fields" :key="col">{{ field.label }}<small v-if="field.unit && !field.label.includes(field.unit)"> ({{ field.unit }})</small></th></tr></thead>
            <tbody><tr v-for="(row, rowIndex) in rows(item)" :key="rowIndex"><td v-for="(value, col) in row" :key="col">{{ fmt(value) }}<small v-if="value != null && item.row_units?.[(page - 1) * pageSize + rowIndex]?.[col]"> {{ item.row_units[(page - 1) * pageSize + rowIndex][col] }}</small></td></tr></tbody>
          </table></div>
          <p v-if="!item.rows.length" class="muted">没有符合条件的数据。</p>
          <el-pagination v-if="item.rows.length > pageSize" v-model:current-page="page" :page-size="pageSize" :total="item.rows.length" layout="prev, pager, next, total" small />
        </template>
        <ResultChart v-else :item="item" :active="active" />
        <p v-for="note in item.notes.filter(n => /截断|双轴|未匹配|固定群体条件无效|两期未确认/.test(n))" :key="note" class="table-note">{{ note }}</p>
        <details class="presentation-sources"><summary>查看数据来源及业务限制（{{ item.sources.length }}个来源）</summary>
          <p v-for="(note, i) in item.notes" :key="i">{{ note }}</p>
          <div v-for="s in item.sources" :key="s.ref + s.dataset" class="presentation-source">
            <strong>{{ s.tool }} · {{ s.dataset }}</strong><p>{{ s.ref }}<span v-if="s.source_task_id"> · 来源Task {{ s.source_turn_index }}（{{ s.source_task_id }}）</span> · {{ s.scope.period?.filter(Boolean).join(' → ') }}</p>
            <button type="button" class="source-button" @click="reveal(s)">查看原始SQL或专业工具调用</button>
          </div>
          <details><summary>行级来源引用</summary><pre>{{ JSON.stringify(item.row_sources, null, 2) }}</pre></details>
        </details>
      </article>
    </div>
  </section>
  <slot />
</template>
<style scoped>
.dynamic-results { display: grid; gap: 12px; }
.dynamic-metrics { margin: 0; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); }
.dynamic-metrics small { display: block; overflow-wrap: anywhere; font-size: 11px; }
.dynamic-metrics strong small { display: inline; }
.dynamic-grid { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 12px; }
.dynamic-item { min-width: 0; padding: 16px; }
.dynamic-item:only-child, .dynamic-table { grid-column: 1 / -1; }
.dynamic-item h3 { margin: 0 0 6px; }
.dynamic-table-scroll { overflow-x: auto; max-width: 100%; }
table { border-collapse: collapse; min-width: 100%; font-size: 12px; }
th, td { padding: 9px 12px; border-bottom: 1px solid #e1eae4; text-align: left; white-space: nowrap; }
th { background: #f0f6f2; }
.presentation-sources { color: #64796a; font-size: 12px; margin-top: 10px; overflow-wrap: anywhere; }
.presentation-sources summary { cursor: pointer; color: #287653; }
.presentation-sources pre { max-height: 240px; overflow: auto; font-size: 11px; }
.presentation-source { padding: 8px 0; border-bottom: 1px solid #e5ede7; }
.source-button { color: #267b5d; background: transparent; border: 0; text-align: left; cursor: pointer; padding: 5px 0; overflow-wrap: anywhere; }
@media(max-width:1100px) { .dynamic-grid { grid-template-columns: minmax(0,1fr); } }
</style>

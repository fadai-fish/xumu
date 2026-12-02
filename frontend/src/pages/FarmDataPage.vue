<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api } from "../api";
import { farmTables, initialValues, payload, displayValue } from "../fields";
import ResourceForm from "../components/ResourceForm.vue";
import CsvImport from "../components/CsvImport.vue";
import TrendChart from "../components/TrendChart.vue";
const table = ref("pig_houses"),
  rows = ref([]),
  counts = ref({}),
  references = ref({}),
  busy = ref(false),
  error = ref("");
const config = computed(() => farmTables[table.value]);
const q = ref(""),
  objectId = ref(""),
  dates = ref(null),
  order = ref("asc");
const dialog = ref(false),
  editing = ref(false),
  values = ref({}),
  saving = ref(false),
  formError = ref(""),
  detail = ref(null);
let request = 0;
async function load() {
  const token = ++request;
  rows.value = [];
  busy.value = true;
  error.value = "";
  try {
    const result = await api(`/${table.value}`, {
      params: {
        q: q.value,
        object_id: objectId.value,
        start: dates.value?.[0],
        end: dates.value?.[1],
        order: order.value,
      },
    });
    if (token === request) rows.value = result.items;
  } catch (e) {
    if (token === request) error.value = e.message;
  } finally {
    if (token === request) busy.value = false;
  }
}
async function refreshReferences() {
  const [health, ...lists] = await Promise.all([
    api("/health"),
    ...["pig_houses", "pig_batches", "breeding_pigs"].map((t) => api(`/${t}`)),
  ]);
  counts.value = health.counts;
  references.value = Object.fromEntries(
    ["pig_houses", "pig_batches", "breeding_pigs"].map((t, i) => [
      t,
      lists[i].items,
    ]),
  );
}
async function refresh() {
  await load();
  try {
    await refreshReferences();
  } catch (e) {
    error.value = e.message;
  }
}
watch(table, () => {
  q.value = "";
  objectId.value = "";
  dates.value = null;
  order.value = "asc";
  detail.value = null;
  load();
});
onMounted(refresh);
function edit(row) {
  editing.value = !!row;
  values.value = initialValues(config.value.fields, row);
  formError.value = "";
  dialog.value = true;
}
async function save() {
  saving.value = true;
  formError.value = "";
  try {
    await api(
      `/${table.value}${editing.value ? "/" + encodeURIComponent(values.value[config.value.pk]) : ""}`,
      {
        method: editing.value ? "PUT" : "POST",
        body: payload(config.value.fields, values.value),
      },
    );
    dialog.value = false;
    ElMessage.success("保存成功");
    await refresh();
  } catch (e) {
    formError.value = e.message;
  } finally {
    saving.value = false;
  }
}
async function view(row) {
  try {
    detail.value = await api(
      `/${table.value}/${encodeURIComponent(row[config.value.pk])}`,
    );
  } catch (e) {
    error.value = e.message;
  }
}
async function remove(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除 ${row[config.value.pk]}？存在关联数据时将无法删除。`,
      "删除确认",
      {
        type: "warning",
        confirmButtonText: "确认删除",
        cancelButtonText: "取消",
      },
    );
  } catch {
    return;
  }
  try {
    await api(`/${table.value}/${encodeURIComponent(row[config.value.pk])}`, {
      method: "DELETE",
    });
    ElMessage.success("已删除");
    await refresh();
  } catch (e) {
    error.value = e.message;
  }
}
const recordCount = computed(() =>
  [
    "feeding_records",
    "growth_records",
    "environment_records",
    "reproduction_records",
    "batch_history_periods",
  ].reduce((s, k) => s + (counts.value[k] || 0), 0),
);
</script>
<template>
  <div class="page-heading">
    <span class="eyebrow">FARM RESOURCES</span>
    <h1>养殖数据管理</h1>
    <p>维护养殖对象与历史业务记录，为智能决策提供真实数据。</p>
  </div>
  <div class="stats">
    <div
      v-for="key in ['pig_houses', 'pig_batches', 'breeding_pigs']"
      :key="key"
      class="stat"
    >
      <span>{{ farmTables[key].label }}</span
      ><strong>{{ counts[key] ?? "—" }} <small>条</small></strong>
    </div>
    <div class="stat">
      <span>养殖业务记录</span
      ><strong
        >{{ Object.keys(counts).length ? recordCount : "—" }}
        <small>条</small></strong
      >
    </div>
  </div>
  <section class="panel">
    <el-tabs v-model="table"
      ><el-tab-pane
        v-for="(c, key) in farmTables"
        :key="key"
        :label="c.label"
        :name="key"
    /></el-tabs>
    <p v-if="table === 'batch_history_periods'" class="table-note">
      历史周期包含起止当天，同一猪群不可重叠。相同群体标识表示已确认成员不变，不能仅凭头数相同填写；未知时留空。日期筛选显示与所选范围相交的记录。
    </p>
    <div class="toolbar">
      <el-input
        v-model="q"
        aria-label="搜索档案或记录"
        placeholder="搜索编号、名称或关键词"
        clearable
        class="search-input"
        @keyup.enter="load"
      />
      <template v-if="config.time">
        <el-select
          v-model="objectId"
          aria-label="筛选养殖对象"
          placeholder="全部对象"
          clearable
          filterable
          class="object-filter"
          ><el-option
            v-for="r in references[config.parent] || []"
            :key="r[farmTables[config.parent].pk]"
            :value="r[farmTables[config.parent].pk]"
            :label="`${r[farmTables[config.parent].pk]} · ${r.name || r.breed}`"
        /></el-select>
        <el-date-picker
          v-model="dates"
          :type="
            table === 'environment_records' ? 'datetimerange' : 'daterange'
          "
          :value-format="
            table === 'environment_records'
              ? 'YYYY-MM-DD HH:mm:ss'
              : 'YYYY-MM-DD'
          "
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          :default-time="[
            new Date(2000, 0, 1, 0, 0, 0),
            new Date(2000, 0, 1, 23, 59, 59),
          ]"
          range-separator="至"
        />
        <el-select v-model="order" aria-label="时间排序" class="order-select"
          ><el-option label="时间升序" value="asc" /><el-option
            label="时间降序"
            value="desc"
        /></el-select>
      </template>
      <el-button :loading="busy" @click="load">查询</el-button
      ><el-button
        @click="
          q = '';
          objectId = '';
          dates = null;
          order = 'asc';
          load();
        "
        >重置</el-button
      >
    </div>
    <div class="row table-toolbar">
      <span class="muted">{{ config.label }} · 当前 {{ rows.length }} 条</span>
      <div class="actions">
        <CsvImport :key="table" :table="table" @imported="refresh" /><el-button
          type="primary"
          @click="edit()"
          >＋ 新增{{ config.time ? "记录" : "档案" }}</el-button
        >
      </div>
    </div>
    <el-alert
      v-if="error"
      :title="error"
      type="error"
      :closable="false"
      class="feedback"
    />
    <el-table
      v-loading="busy"
      :data="rows"
      border
      stripe
      max-height="480"
      :row-key="config.pk"
      empty-text="暂无记录，请调整筛选或新增数据"
    >
      <el-table-column
        v-for="f in config.fields"
        :key="f.key"
        :label="f.label"
        :min-width="config.columnWidths?.[f.key] ?? (f.type === 'datetime' ? 180 : f.table ? 185 : 135)"
        ><template #default="{ row }">{{
          displayValue(f, row[f.key], references)
        }}</template></el-table-column
      >
      <el-table-column label="操作" fixed="right" width="180"
        ><template #default="{ row }"
          ><el-button link type="primary" @click="view(row)">详情</el-button
          ><el-button link type="primary" @click="edit(row)">编辑</el-button
          ><el-button link type="danger" @click="remove(row)"
            >删除</el-button
          ></template
        ></el-table-column
      >
    </el-table>
    <p class="table-note">
      预置数据为模拟数据 · 业务截止日 2026-08-15 · 日期与时间口径：Asia/Shanghai
    </p>
    <TrendChart
      v-if="config.trend"
      :key="table"
      :config="config"
      :rows="rows"
    />
  </section>
  <el-dialog
    v-model="dialog"
    :title="`${editing ? '编辑' : '新增'}${config.label}`"
    width="740px"
    :close-on-click-modal="false"
    :show-close="!saving"
    :close-on-press-escape="!saving"
  >
    <ResourceForm
      :fields="config.fields"
      :values="values"
      :references="references"
      :locked-key="editing ? config.pk : undefined"
    />
    <el-alert
      v-if="formError"
      :title="formError"
      type="error"
      :closable="false"
      class="feedback"
    />
    <template #footer
      ><el-button :disabled="saving" @click="dialog = false">取消</el-button
      ><el-button type="primary" :loading="saving" @click="save"
        >保存</el-button
      ></template
    >
  </el-dialog>
  <el-dialog
    :model-value="!!detail"
    :title="`${config.label}详情`"
    width="760px"
    @update:model-value="detail = null"
  >
    <el-descriptions v-if="detail" :column="2" border
      ><el-descriptions-item
        v-for="f in config.fields"
        :key="f.key"
        :label="f.label"
        >{{ displayValue(f, detail[f.key], references) }}</el-descriptions-item
      ></el-descriptions
    >
  </el-dialog>
</template>

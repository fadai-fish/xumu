<script setup>
import { onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api, safeUrl } from "../api";
import {
  domains,
  metrics,
  standardFields,
  initialValues,
  payload,
  displayValue,
  weightRange,
  referenceValue,
} from "../fields";
import ResourceForm from "./ResourceForm.vue";
import CsvImport from "./CsvImport.vue";
const rows = ref([]),
  domain = ref(""),
  metric = ref(""),
  busy = ref(false),
  error = ref(""),
  dialog = ref(false),
  editing = ref(false),
  values = ref({}),
  saving = ref(false),
  formError = ref(""),
  detail = ref(null);
const matchOpen = ref(false),
  matchValues = ref({}),
  matchBusy = ref(false),
  matchResult = ref(null),
  matchError = ref("");
const matchFields = [
  ...standardFields.filter((f) =>
    ["domain", "metric", "unit", "stage", "conditions"].includes(f.key),
  ),
  { key: "weight_kg", label: "体重（kg）", type: "number", optional: true },
];
async function load() {
  busy.value = true;
  error.value = "";
  try {
    rows.value = (
      await api("/reference_standards", {
        params: { domain: domain.value, metric: metric.value },
      })
    ).items;
  } catch (e) {
    rows.value = [];
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
onMounted(load);
function edit(row) {
  editing.value = !!row;
  values.value = initialValues(standardFields, row);
  formError.value = "";
  dialog.value = true;
}
async function save() {
  saving.value = true;
  formError.value = "";
  try {
    const body = payload(standardFields, values.value);
    if (editing.value) delete body.standard_id;
    await api(
      `/reference_standards${editing.value ? "/" + encodeURIComponent(values.value.standard_id) : ""}`,
      { method: editing.value ? "PATCH" : "POST", body },
    );
    dialog.value = false;
    ElMessage.success("标准已保存");
    await load();
  } catch (e) {
    formError.value = e.message;
  } finally {
    saving.value = false;
  }
}
async function view(row) {
  try {
    detail.value = await api(
      `/reference_standards/${encodeURIComponent(row.standard_id)}`,
    );
  } catch (e) {
    error.value = e.message;
  }
}
async function remove(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除参考标准 ${row.standard_id}？`,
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
    await api(`/reference_standards/${encodeURIComponent(row.standard_id)}`, {
      method: "DELETE",
    });
    ElMessage.success("已删除");
    await load();
  } catch (e) {
    error.value = e.message;
  }
}
function startMatch() {
  matchValues.value = initialValues(matchFields);
  matchResult.value = null;
  matchError.value = "";
  matchOpen.value = true;
}
async function match() {
  matchBusy.value = true;
  matchError.value = "";
  matchResult.value = null;
  try {
    matchResult.value = await api("/reference_standards/match", {
      method: "POST",
      body: payload(matchFields, matchValues.value),
    });
  } catch (e) {
    matchError.value = e.message;
  } finally {
    matchBusy.value = false;
  }
}
const label = (options, value) =>
  options.find((o) => o.value === value)?.label || value || "—";
</script>
<template>
  <el-alert
    title="专业指南参考目标或最适范围，不是法规强制合规限值。匹配时需核对阶段、体重、单位及实际适用条件。"
    type="info"
    :closable="false"
    class="feedback"
  />
  <div class="toolbar">
    <el-select
      v-model="domain"
      class="domain-select"
      aria-label="标准领域筛选"
      clearable
      placeholder="全部领域"
      ><el-option
        v-for="d in domains"
        :key="d.value"
        :value="d.value"
        :label="d.label" /></el-select
    ><el-select
      v-model="metric"
      class="metric-select"
      clearable
      filterable
      allow-create
      default-first-option
      placeholder="筛选指标"
      aria-label="标准指标筛选"
      ><el-option
        v-for="m in metrics"
        :key="m.value"
        :value="m.value"
        :label="m.label" /></el-select
    ><el-button :loading="busy" @click="load">查询</el-button
    ><el-button @click="startMatch">适用条件匹配</el-button>
  </div>
  <div class="row table-toolbar">
    <span class="muted">当前 {{ rows.length }} 条参考标准</span>
    <div class="actions">
      <CsvImport table="reference_standards" @imported="load" /><el-button
        type="primary"
        @click="edit()"
        >＋ 新增标准</el-button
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
    :data="rows"
    v-loading="busy"
    border
    stripe
    max-height="580"
    row-key="standard_id"
    empty-text="暂无匹配筛选条件的标准"
  >
    <el-table-column label="标准编号" prop="standard_id" width="115" />
    <el-table-column label="领域 / 指标" min-width="170"
      ><template #default="{ row }"
        ><el-tag size="small">{{ label(domains, row.domain) }}</el-tag>
        <p>{{ label(metrics, row.metric) }}</p></template
      ></el-table-column
    >
    <el-table-column label="参考值与单位" min-width="190"
      ><template #default="{ row }">{{
        referenceValue(row)
      }}</template></el-table-column
    >
    <el-table-column label="适用阶段 / 体重" min-width="165"
      ><template #default="{ row }"
        >{{
          displayValue(
            standardFields.find((f) => f.key === "stage"),
            row.stage,
          )
        }}
        <p>{{ weightRange(row) }}</p></template
      ></el-table-column
    >
    <el-table-column label="适用条件" prop="conditions" min-width="240" />
    <el-table-column label="来源" min-width="150"
      ><template #default="{ row }"
        >{{ row.source_id || "未注明资料" }} · {{ row.locator || "未注明位置" }}
        <p>
          <a
            v-if="safeUrl(row.source_url)"
            :href="safeUrl(row.source_url)"
            target="_blank"
            rel="noopener noreferrer"
            >查看来源 ↗</a
          >
        </p></template
      ></el-table-column
    >
    <el-table-column label="状态" width="85"
      ><template #default="{ row }"
        ><el-tag :type="row.status === 'active' ? 'success' : 'info'">{{
          row.status === "active" ? "启用" : "停用"
        }}</el-tag></template
      ></el-table-column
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
    区间 [ ] 表示包含边界，( )
    表示不包含边界。总赖氨酸不可直接与SID赖氨酸参考值比较。
  </p>
  <el-dialog
    v-model="dialog"
    :title="editing ? '编辑参考标准' : '新增参考标准'"
    width="780px"
    :close-on-click-modal="false"
    :show-close="!saving"
    :close-on-press-escape="!saving"
    ><ResourceForm
      :fields="standardFields"
      :values="values"
      :locked-key="editing ? 'standard_id' : undefined"
    /><el-alert
      v-if="formError"
      :title="formError"
      type="error"
      :closable="false"
    /><template #footer
      ><el-button :disabled="saving" @click="dialog = false">取消</el-button
      ><el-button type="primary" :loading="saving" @click="save"
        >保存</el-button
      ></template
    ></el-dialog
  >
  <el-dialog
    :model-value="!!detail"
    title="专业参考标准详情"
    width="850px"
    @update:model-value="detail = null"
    ><template v-if="detail"
      ><el-descriptions :column="2" border
        ><el-descriptions-item
          v-for="f in standardFields"
          :key="f.key"
          :label="f.label"
          >{{ displayValue(f, detail[f.key]) }}</el-descriptions-item
        ></el-descriptions
      >
      <p>适用体重：{{ weightRange(detail) }}</p></template
    ></el-dialog
  >
  <el-dialog v-model="matchOpen" title="专业参考标准适用条件匹配" width="760px"
    ><ResourceForm :fields="matchFields" :values="matchValues" /><el-button
      type="primary"
      :loading="matchBusy"
      @click="match"
      >查询适用标准</el-button
    ><el-alert
      v-if="matchError"
      :title="matchError"
      type="error"
      :closable="false"
      class="feedback"
    />
    <div v-if="matchResult" class="match-result">
      <el-alert
        :title="matchResult.message"
        :type="matchResult.status === 'matched' ? 'success' : 'warning'"
        :closable="false"
      />
      <p class="muted">{{ matchResult.note }}</p>
      <pre v-if="matchResult.missing_conditions?.length" class="snippet">{{
        matchResult.missing_conditions
      }}</pre>
      <div v-for="r in matchResult.matches" :key="r.standard_id" class="chunk">
        <strong>{{ r.standard_id }} · {{ referenceValue(r) }}</strong>
        <p>{{ weightRange(r) }} · {{ r.conditions }}</p>
      </div>
    </div></el-dialog
  >
</template>

<script setup>
import { onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api, safeUrl } from "../api";
import { domains, documentFields, initialValues, payload } from "../fields";
import ResourceForm from "./ResourceForm.vue";
const rows = ref([]),
  q = ref(""),
  domain = ref(""),
  busy = ref(false),
  error = ref(""),
  notice = ref("");
const dialog = ref(false),
  editing = ref(null),
  values = ref({}),
  file = ref(null),
  saving = ref(false),
  formError = ref(""),
  detail = ref(null);
const replacement = ref(),
  replaceId = ref(null),
  mutating = ref(false);
const searchQuery = ref(""),
  searchDomains = ref([]),
  topK = ref(5),
  results = ref([]),
  searchBusy = ref(false),
  searchError = ref(""),
  searched = ref(false);
const statusLabels = {
  indexed: "已索引",
  pending: "待构建",
  building: "构建中",
  failed: "索引失败",
  unconfigured: "未配置",
};
const domainLabel = (value) =>
  domains.find((d) => d.value === value)?.label || value;
async function load() {
  busy.value = true;
  error.value = "";
  try {
    rows.value = (
      await api("/knowledge/documents", {
        params: { q: q.value, domain: domain.value },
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
function indexFeedback(result, verb = "文档已保存") {
  const index = result.index || result;
  if (["indexed", "empty"].includes(index.status)) {
    notice.value = "";
    ElMessage.success(
      `${verb}，${index.status === "empty" ? "索引为空" : "索引已更新"}`,
    );
  } else
    notice.value = `${verb}，但索引尚不可用：${index.message || statusLabels[index.status] || index.status}。请检查配置后重建索引。`;
  // Search results must not retain deleted/changed snippets after a mutation.
  results.value = [];
  searched.value = false;
}
function edit(row) {
  editing.value = row?.id || null;
  values.value = initialValues(documentFields, row);
  file.value = null;
  formError.value = "";
  dialog.value = true;
}
async function save() {
  saving.value = true;
  formError.value = "";
  try {
    let result;
    if (editing.value)
      result = await api(
        `/knowledge/documents/${encodeURIComponent(editing.value)}`,
        { method: "PATCH", body: payload(documentFields, values.value) },
      );
    else {
      if (!file.value)
        throw new Error("请选择 MD、TXT、DOCX 或文字型PDF文件。");
      const body = new FormData();
      body.append("file", file.value);
      for (const [k, v] of Object.entries(
        payload(documentFields, values.value),
      ))
        if (v != null && v !== "")
          body.append(k, k === "domains" ? v.join(",") : v);
      result = await api("/knowledge/documents", { method: "POST", body });
    }
    indexFeedback(result);
    dialog.value = false;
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
      `/knowledge/documents/${encodeURIComponent(row.id)}`,
    );
  } catch (e) {
    error.value = e.message;
  }
}
async function remove(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除“${row.title}”？其分块将同时删除并重建索引。`,
      "删除知识文档",
      {
        type: "warning",
        confirmButtonText: "确认删除",
        cancelButtonText: "取消",
      },
    );
  } catch {
    return;
  }
  mutating.value = true;
  error.value = "";
  try {
    const r = await api(`/knowledge/documents/${encodeURIComponent(row.id)}`, {
      method: "DELETE",
    });
    indexFeedback(r, "文档已删除");
    await load();
  } catch (e) {
    error.value = e.message;
  } finally {
    mutating.value = false;
  }
}
function chooseReplacement(row) {
  replaceId.value = row.id;
  replacement.value.click();
}
async function replaceContent(event) {
  const selected = event.target.files[0];
  event.target.value = "";
  if (!selected) return;
  try {
    await ElMessageBox.confirm(
      `使用“${selected.name}”替换文档内容并重建索引？`,
      "替换文档内容",
      { confirmButtonText: "确认替换", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  mutating.value = true;
  error.value = "";
  try {
    const body = new FormData();
    body.append("file", selected);
    indexFeedback(
      await api(
        `/knowledge/documents/${encodeURIComponent(replaceId.value)}/content`,
        { method: "PUT", body },
      ),
      "内容已替换",
    );
    await load();
  } catch (e) {
    error.value = e.message;
  } finally {
    mutating.value = false;
  }
}
async function rebuild() {
  mutating.value = true;
  error.value = "";
  results.value = [];
  searched.value = false;
  try {
    indexFeedback(
      await api("/knowledge/rebuild", { method: "POST" }),
      "知识库已重建",
    );
    await load();
  } catch (e) {
    error.value = e.message;
    await load();
    error.value = e.message;
  } finally {
    mutating.value = false;
  }
}
async function search() {
  searchBusy.value = true;
  searchError.value = "";
  results.value = [];
  searched.value = false;
  try {
    results.value = (
      await api("/knowledge/search", {
        method: "POST",
        body: {
          query: searchQuery.value,
          top_k: topK.value,
          domains: searchDomains.value.length ? searchDomains.value : null,
        },
      })
    ).items;
    searched.value = true;
  } catch (e) {
    searchError.value = e.message;
  } finally {
    searchBusy.value = false;
  }
}
</script>
<template>
  <div class="toolbar">
    <el-input
      v-model="q"
      class="search-input"
      placeholder="搜索文档标题"
      aria-label="搜索文档标题"
      clearable
      @keyup.enter="load"
    /><el-select
      v-model="domain"
      class="domain-select"
      aria-label="文档领域筛选"
      clearable
      placeholder="全部领域"
      ><el-option
        v-for="d in domains"
        :key="d.value"
        :value="d.value"
        :label="d.label" /></el-select
    ><el-button :loading="busy" @click="load">查询</el-button>
    <div class="actions">
      <el-button :loading="mutating" @click="rebuild">重建索引</el-button
      ><el-button type="primary" :disabled="mutating" @click="edit()"
        >＋ 导入文档</el-button
      >
    </div>
  </div>
  <p class="muted">
    当前 {{ rows.length }} 份文档 · 支持 Markdown、TXT、DOCX 与文字型 PDF
  </p>
  <el-alert
    v-if="notice"
    :title="notice"
    type="warning"
    :closable="false"
    class="feedback"
  />
  <el-alert
    v-if="error"
    :title="error"
    type="error"
    :closable="false"
    class="feedback"
  />
  <el-table
    :data="rows"
    v-loading="busy || mutating"
    stripe
    border
    max-height="530"
    empty-text="暂无知识文档"
    row-key="id"
  >
    <el-table-column label="资料编号" prop="source_id" width="100" />
    <el-table-column label="文档标题" min-width="270"
      ><template #default="{ row }"
        ><strong class="document-title">{{ row.title }}</strong>
        <div class="muted small">{{ row.filename }}</div></template
      ></el-table-column
    >
    <el-table-column label="领域" min-width="145"
      ><template #default="{ row }"
        ><el-tag
          v-for="d in row.domains"
          :key="d"
          size="small"
          class="domain-tag"
          >{{ domainLabel(d) }}</el-tag
        ></template
      ></el-table-column
    >
    <el-table-column label="资料性质与来源" min-width="240"
      ><template #default="{ row }"
        ><p class="small">{{ row.source_note || "未注明资料性质" }}</p>
        <a
          v-if="safeUrl(row.source_url)"
          :href="safeUrl(row.source_url)"
          target="_blank"
          rel="noopener noreferrer"
          >查看原始来源 ↗</a
        ><span v-else class="muted">{{
          row.source_url || "未提供来源网址"
        }}</span></template
      ></el-table-column
    >
    <el-table-column label="索引状态" width="110"
      ><template #default="{ row }"
        ><el-tag
          :type="
            row.index_status === 'indexed'
              ? 'success'
              : row.index_status === 'failed'
                ? 'danger'
                : 'warning'
          "
          >{{ statusLabels[row.index_status] || row.index_status }}</el-tag
        ></template
      ></el-table-column
    >
    <el-table-column label="操作" fixed="right" width="205"
      ><template #default="{ row }"
        ><el-button link type="primary" :disabled="mutating" @click="view(row)"
          >详情</el-button
        ><el-button link type="primary" :disabled="mutating" @click="edit(row)"
          >编辑</el-button
        ><el-button
          link
          type="primary"
          :disabled="mutating"
          @click="chooseReplacement(row)"
          >替换</el-button
        ><el-button link type="danger" :disabled="mutating" @click="remove(row)"
          >删除</el-button
        ></template
      ></el-table-column
    >
  </el-table>
  <p class="table-note">
    初始知识资料是根据公开专业资料整理的摘要，非原文全文、非国家标准。
  </p>
  <input
    ref="replacement"
    type="file"
    class="hidden"
    accept=".md,.txt,.docx,.pdf"
    aria-label="替换文档文件"
    @change="replaceContent"
  />
  <section class="retrieval">
    <div class="section-heading">
      <span class="eyebrow">KNOWLEDGE RETRIEVAL</span>
      <h2>知识检索测试</h2>
      <p class="muted">输入养殖问题，查看真实命中的知识片段及来源。</p>
    </div>
    <div class="toolbar">
      <el-input
        v-model="searchQuery"
        placeholder="例如：高温对生猪采食量有什么影响？"
        aria-label="知识检索问题"
        class="query-input"
        @keyup.enter="search"
      /><el-select
        v-model="searchDomains"
        multiple
        collapse-tags
        placeholder="全部领域"
        aria-label="检索领域"
        class="domain-select"
        ><el-option
          v-for="d in domains"
          :key="d.value"
          :label="d.label"
          :value="d.value" /></el-select
      ><label class="inline-label"
        >Top-K
        <el-input-number
          v-model="topK"
          :min="1"
          :max="50"
          :precision="0"
          aria-label="检索数量"
          style="width: 110px" /></label
      ><el-button
        type="primary"
        :loading="searchBusy"
        :disabled="!searchQuery.trim() || mutating"
        @click="search"
        >检索</el-button
      >
    </div>
    <el-alert
      v-if="searchError"
      :title="searchError"
      type="error"
      :closable="false"
    />
    <el-empty
      v-if="searched && !results.length"
      description="没有命中的知识片段"
      :image-size="60"
    />
    <el-collapse class="search-results"
      ><el-collapse-item
        v-for="(r, i) in results"
        :key="r.chunk_id"
        :name="r.chunk_id"
        ><template #title
          ><span class="result-heading"
            ><span class="result-number">{{ i + 1 }}</span
            ><strong>{{ r.source_id || r.document_id }} · {{ r.title }}</strong
            ><el-tag size="small">相似度 {{ r.score.toFixed(4) }}</el-tag></span
          ></template
        >
        <div class="result-meta">
          {{ r.domains.map(domainLabel).join(" / ") }} · {{ r.location }} · 分块
          {{ r.chunk_id }}
        </div>
        <pre class="snippet">{{ r.content }}</pre>
        <a
          v-if="safeUrl(r.source_url)"
          :href="safeUrl(r.source_url)"
          target="_blank"
          rel="noopener noreferrer"
          >{{ r.source_url }}</a
        >
        <p class="muted small">{{ r.source_note }}</p></el-collapse-item
      ></el-collapse
    >
  </section>
  <el-dialog
    v-model="dialog"
    :title="editing ? '编辑知识文档' : '导入知识文档'"
    width="740px"
    :close-on-click-modal="false"
    :show-close="!saving"
    :close-on-press-escape="!saving"
  >
    <ResourceForm :fields="documentFields" :values="values" />
    <div v-if="!editing" class="upload-field">
      <label
        >文档文件（必选）<input
          type="file"
          accept=".md,.txt,.docx,.pdf"
          aria-label="知识文档文件"
          @change="file = $event.target.files[0] || null"
      /></label>
      <p class="muted small">
        PDF需含可提取文字；扫描件暂不支持。保存后同步更新索引，请稍候。
      </p>
    </div>
    <el-alert
      v-if="formError"
      :title="formError"
      type="error"
      :closable="false"
      class="feedback"
    />
    <template #footer
      ><el-button :disabled="saving" @click="dialog = false">取消</el-button
      ><el-button type="primary" :loading="saving" @click="save">{{
        saving ? "保存并更新索引中…" : "保存"
      }}</el-button></template
    >
  </el-dialog>
  <el-dialog
    :model-value="!!detail"
    title="文档详情与实际分块"
    width="900px"
    @update:model-value="detail = null"
  >
    <template v-if="detail"
      ><h2>{{ detail.title }}</h2>
      <p>
        {{ detail.source_id || detail.id }} ·
        {{ detail.domains.map(domainLabel).join(" / ") }} ·
        {{ statusLabels[detail.index_status] || detail.index_status }}
      </p>
      <p class="muted">{{ detail.source_note }}</p>
      <a
        v-if="safeUrl(detail.source_url)"
        :href="safeUrl(detail.source_url)"
        target="_blank"
        rel="noopener noreferrer"
        >{{ detail.source_url }}</a
      >
      <h3>文档分块（{{ detail.chunks.length }}）</h3>
      <div v-for="chunk in detail.chunks" :key="chunk.id" class="chunk">
        <div class="muted">
          分块 {{ chunk.chunk_no }} · {{ chunk.location }}
        </div>
        <pre class="snippet">{{ chunk.content }}</pre>
      </div></template
    >
  </el-dialog>
</template>

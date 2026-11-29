<script setup>
import { ref } from "vue";
import { api, downloadTemplate } from "../api";
const props = defineProps({ table: String });
const emit = defineEmits(["imported"]);
const input = ref(),
  busy = ref(false),
  message = ref(""),
  error = ref(""),
  open = ref(false);
async function download() {
  try {
    await downloadTemplate(props.table);
  } catch (e) {
    error.value = e.message;
    open.value = true;
  }
}
async function upload(event) {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  busy.value = true;
  error.value = "";
  message.value = "";
  open.value = true;
  try {
    const body = new FormData();
    body.append("file", file);
    const result = await api(`/${props.table}/import`, {
      method: "POST",
      body,
    });
    message.value = `导入完成：新增 ${result.inserted} 条${result.skipped ? `，跳过 ${result.skipped} 条` : ""}。`;
    emit("imported");
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <el-button @click="download">下载CSV模板</el-button>
  <el-button :loading="busy" @click="input.click()">导入CSV</el-button>
  <input
    ref="input"
    class="hidden"
    type="file"
    accept=".csv"
    aria-label="CSV导入文件"
    @change="upload"
  />
  <el-dialog
    v-model="open"
    title="CSV导入结果"
    width="620px"
    :close-on-click-modal="!busy"
    :show-close="!busy"
  >
    <p v-if="busy">正在校验并导入，请稍候…</p>
    <el-alert
      v-if="message"
      type="success"
      :title="message"
      :closable="false"
    />
    <el-alert v-if="error" type="error" title="导入未完成" :closable="false">
      <pre class="error-text">{{ error }}</pre>
    </el-alert>
  </el-dialog>
</template>

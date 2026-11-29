<script setup>
import { ref } from "vue";
import DocumentsPanel from "../components/DocumentsPanel.vue";
import StandardsPanel from "../components/StandardsPanel.vue";
const tab = ref("documents");
</script>
<template>
  <div class="page-heading">
    <span class="eyebrow">LIVESTOCK KNOWLEDGE</span>
    <h1>畜牧知识管理</h1>
    <p>维护领域资料与专业参考标准，保留每一条知识的适用范围与来源。</p>
  </div>
  <section class="panel">
    <el-tabs v-model="tab"
      ><el-tab-pane label="领域知识" name="documents" /><el-tab-pane
        label="专业参考标准"
        name="standards" /></el-tabs
    ><DocumentsPanel v-if="tab === 'documents'" /><StandardsPanel v-else />
  </section>
</template>

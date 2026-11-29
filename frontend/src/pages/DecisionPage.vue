<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
const props = defineProps({ selectedTask: Object });
const question = ref(""),
  objects = ref([]),
  groups = ref([]),
  error = ref(""),
  loading = ref(false),
  attachment = ref(null);
const scenes = [
  {
    title: "营养智能决策",
    icon: "营",
    description: "日粮组成 · 营养摄入 · 参考目标",
    example:
      "分析PG-001在2026年8月9日至15日的营养摄入，日粮粗蛋白含量是否符合适用参考目标？",
  },
  {
    title: "环控智能决策",
    icon: "环",
    description: "温湿度 · 气体浓度 · 环境趋势",
    example:
      "在高温天气管理场景下，分析A01育肥猪舍2026年8月9日至15日的环境记录。",
  },
  {
    title: "育种智能决策",
    icon: "育",
    description: "繁殖表现 · 同胎次比较 · 选种参考",
    example:
      "比较S001、S002、S003在第2至4胎的繁殖表现，说明记录数量及比较局限。",
  },
  {
    title: "生产智能决策",
    icon: "产",
    description: "生长趋势 · 料肉比 · 出栏估算",
    example:
      "比较PG-001在2026年8月1日末至8日末和8日末至15日末的生产指标，估算达到110kg还需多少天。",
  },
];
async function load() {
  loading.value = true;
  error.value = "";
  try {
    const lists = await Promise.all(
      ["pig_batches", "pig_houses", "breeding_pigs"].map((t) => api(`/${t}`)),
    );
    groups.value = lists.map((r, i) => ({
      label: ["猪群", "猪舍", "种猪"][i],
      items: r.items.map((o) => ({
        value: `${["batch", "house", "pig"][i]}:${o[["batch_id", "house_id", "pig_id"][i]]}`,
        label: `${o[["batch_id", "house_id", "pig_id"][i]]} · ${o.name || o.breed}`,
      })),
    }));
  } catch (e) {
    error.value = e.message;
  } finally {
    loading.value = false;
  }
}
onMounted(load);
</script>
<template>
  <div class="decision-home">
    <el-alert
      v-if="selectedTask"
      type="info"
      :closable="false"
      :title="`已选择历史任务：${selectedTask.title}`"
      description="本阶段支持选择历史任务；完整报告、图表与引用展示待下一阶段联调。"
      class="feedback"
    />
    <div class="hero-heading">
      <span class="eyebrow">SMART FARMING · ASSISTED DECISIONS</span>
      <h1>让每一份养殖数据<br /><span>成为有依据的决策。</span></h1>
      <p>围绕营养、环境、育种与生产，在一个入口描述你的养殖问题。</p>
    </div>
    <div class="scene-grid">
      <button
        v-for="s in scenes"
        :key="s.title"
        class="scene-card"
        @click="question = s.example"
      >
        <span class="scene-icon">{{ s.icon }}</span>
        <div>
          <h3>{{ s.title }}</h3>
          <p>{{ s.description }}</p>
        </div>
        <span class="scene-arrow">↗</span>
      </button>
    </div>
    <section class="composer">
      <el-input
        v-model="question"
        type="textarea"
        :rows="4"
        resize="vertical"
        aria-label="养殖问题"
        placeholder="描述你想了解的问题，也可选择上方场景填入示例…"
      />
      <div class="composer-controls">
        <el-select
          v-model="objects"
          multiple
          collapse-tags
          :max-collapse-tags="2"
          filterable
          :loading="loading"
          aria-label="关联养殖对象"
          placeholder="关联猪群、猪舍或多个种猪"
          style="flex: 1; min-width: 260px"
          ><el-option-group
            v-for="group in groups"
            :key="group.label"
            :label="group.label"
            ><el-option
              v-for="o in group.items"
              :key="o.value"
              :value="o.value"
              :label="o.label" /></el-option-group
        ></el-select>
        <label class="file-button"
          >＋ 临时附件<input
            type="file"
            class="hidden"
            accept=".csv,.txt"
            aria-label="临时数据附件"
            @change="attachment = $event.target.files[0] || null" /></label
        ><el-button type="primary" disabled>发送 · 待联调</el-button>
      </div>
      <div v-if="attachment" class="attachment">
        {{ attachment.name }}
        <el-button link @click="attachment = null">移除</el-button
        ><span class="muted">仅本页暂存，尚未上传</span>
      </div>
      <el-alert
        v-if="error"
        :title="error"
        type="error"
        :closable="false"
      /><el-button v-if="error" link @click="load">重新加载对象</el-button>
    </section>
    <p class="decision-note">
      当前可维护养殖数据与知识资源。正式决策、追问与报告将在下一阶段接入。
    </p>
  </div>
</template>

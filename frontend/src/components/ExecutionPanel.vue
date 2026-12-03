<script setup>
import { computed } from "vue";
import { domains } from "../fields";
const props = defineProps({ task: Object, busy: Boolean });
const metadata = (name) => props.task.skill_catalog?.find((s) => s.name === name)
  || props.task.tool_calls?.find((c) => c.name === "load_skill" && c.status === "success" && c.result?.name === name)?.result;
const label = (name) => domains.find((d) => d.value === name)?.label || name;
const description = (name) => metadata(name)?.description || "";
const loads = computed(
  () =>
    props.task.tool_calls?.filter(
      (c) =>
        c.name === "load_skill" &&
        c.status === "success" &&
        !c.result?.already_loaded,
    ) || [],
);
const status = { success: "成功", error: "失败", skipped: "未执行" };
const names = {
  get_session_result: "读取会话历史结果",
  set_result_presentation: "设置分析结果展示",
  get_database_schema: "获取数据库Schema",
  execute_readonly_sql: "执行SQL查询",
  load_skill: "加载Skill",
  find_objects: "查找养殖对象",
  get_object_details: "读取对象档案",
  search_knowledge: "检索专业知识",
  query_reference_standards: "匹配参考标准",
  ask_user: "请求用户补充",
  analyze_nutrition: "营养分析",
  analyze_temporary_nutrition: "临时营养分析",
  analyze_environment: "环境分析",
  compare_reproduction: "繁殖比较",
  analyze_growth: "生产分析",
  compare_growth_periods: "生产周期比较",
  estimate_market_days: "出栏时间估算",
};
</script>
<template>
  <aside class="execution-panel panel">
    <span class="eyebrow">AGENT EXECUTION</span>
    <h2>实际执行详情</h2>
    <p class="muted small">
      {{
        busy
          ? "正在执行，事件由后端实时返回。"
          : "查看当前任务保存的实际执行记录。"
      }}
    </p>
    <p v-if="task.compatibility_note" class="small muted">{{ task.compatibility_note }}</p>
    <details v-if="task.skill_errors?.length">
      <summary>Skill目录校验提示（{{ task.skill_errors.length }}项）</summary>
      <p v-for="(issue, i) in task.skill_errors" :key="i" class="small muted">{{ issue.directory }}：{{ issue.error }}</p>
    </details>
    <h3>已加载Skill</h3>
    <div class="skill-tags">
      <el-tag v-for="name in task.loaded_skills || []" :key="name" :title="description(name)"
        >{{ label(name) }}{{ label(name) !== name ? ` · ${name}` : "" }}</el-tag
      ><span v-if="!task.loaded_skills?.length" class="muted small"
        >尚未加载领域Skill</span
      >
    </div>
    <p v-for="name in task.loaded_skills || []" :key="`desc-${name}`" class="small muted">{{ description(name) ? `${label(name)}：${description(name)}` : "" }}</p>
    <p v-if="loads.length" class="small muted">
      加载顺序：{{ loads.map((c) => label(c.result.name)).join(" → ") }}
    </p>
    <div class="execution-list">
      <details
        v-for="(call, index) in task.tool_calls || []"
        :key="call.tool_call_id || index"
        class="execution-call"
        :data-result-ref="call.result_ref"
        :data-tool-call-id="call.tool_call_id"
      >
        <summary>
          <span class="trace-number">{{ index + 1 }}</span
          ><span
            >{{ names[call.name] || call.name
            }}<small>{{ call.name }} · 第{{ call.round }}轮</small></span
          ><el-tag
            size="small"
            :type="
              call.status === 'success'
                ? 'success'
                : call.status === 'error'
                  ? 'danger'
                  : 'info'
            "
            >{{ status[call.status] || call.status }}</el-tag
          >
        </summary>
        <p v-if="call.result_ref" class="small muted">结果引用：{{ call.result_ref }}</p>
        <h4>输入参数</h4>
        <pre>{{ JSON.stringify(call.arguments, null, 2) }}</pre>
        <h4>执行结果</h4>
        <pre>{{ JSON.stringify(call.result, null, 2) }}</pre>
      </details>
    </div>
    <p v-if="!task.tool_calls?.length" class="muted small">暂无工具执行记录</p>
    <details class="round-details">
      <summary>每轮开放工具（{{ task.round_tools?.length || 0 }}轮）</summary>
      <div
        v-for="r in task.round_tools || []"
        :key="r.round"
        class="round-entry"
      >
        <strong
          >第{{ r.round }}轮{{
            r.final_only ? " · 仅生成有限结论" : ""
          }}</strong
        >
        <p>已加载：{{ r.loaded_skills.map(label).join("、") || "无" }}</p>
        <ul>
          <li v-for="name in r.available_tools" :key="name">{{ name }}</li>
        </ul>
        <p v-if="!r.available_tools.length">本轮不开放工具</p>
      </div>
    </details>
  </aside>
</template>

<style scoped>
.skill-tags :deep(.el-tag) { max-width: 100%; height: auto; min-height: 24px; white-space: normal; }
.skill-tags :deep(.el-tag__content), .small { overflow-wrap: anywhere; }
</style>

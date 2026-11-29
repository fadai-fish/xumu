<script setup>
import { computed } from "vue";
import TrendChart from "./TrendChart.vue";
const props = defineProps({ task: Object });
const professional = [
  "analyze_nutrition",
  "analyze_temporary_nutrition",
  "analyze_environment",
  "compare_reproduction",
  "analyze_growth",
  "compare_growth_periods",
  "estimate_market_days",
];
const names = {
  analyze_nutrition: "营养摄入",
  analyze_temporary_nutrition: "临时营养摄入",
  analyze_environment: "猪舍环境",
  compare_reproduction: "繁殖表型比较",
  analyze_growth: "生长与生产",
  compare_growth_periods: "相邻周期生产比较",
  estimate_market_days: "目标体重估算",
};
const labels = {
  feed_kg_per_head_day: "单头日均采食量",
  crude_protein_pct: "日粮粗蛋白",
  total_lysine_pct: "日粮总赖氨酸",
  digestible_energy_mj_kg: "日粮消化能",
  crude_protein_g_head_day: "日均粗蛋白摄入",
  total_lysine_g_head_day: "日均总赖氨酸摄入",
  digestible_energy_mj_head_day: "日均消化能摄入",
  temperature_c: "温度",
  humidity_pct: "相对湿度",
  ammonia_ppm: "氨气浓度",
  co2_ppm: "二氧化碳浓度",
};
const judgments = {
  below_reference: "低于参考",
  above_reference: "高于参考",
  within_reference: "参考范围内",
  not_evaluated: "未评价",
};
const fmt = (v) =>
  v == null
    ? "—"
    : typeof v === "number"
      ? new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 3 }).format(v)
      : v;
// Only the current user turn supplies the primary metrics. Earlier results stay in the trace.
// Keep different argument sets separate and label them; do not infer which period a report meant.
const calls = computed(() => {
  const offset = props.task.user_inputs?.at(-1)?.tool_call_offset;
  const current = (props.task.tool_calls || [])
    .slice(offset ?? 0)
    .filter((c) => c.status === "success" && professional.includes(c.name));
  const latest = new Map();
  for (const c of current) {
    const key =
      c.name +
      JSON.stringify(c.arguments, Object.keys(c.arguments || {}).sort());
    latest.set(key, c);
  }
  const list = [...latest.values()];
  return list.filter(
    (c) =>
      c.name !== "analyze_growth" ||
      !list.some(
        (x) =>
          x.name === "compare_growth_periods" &&
          [x.result.previous, x.result.current].some(
            (r) =>
              r.object?.batch_id === c.result.object?.batch_id &&
              JSON.stringify(r.period) === JSON.stringify(c.result.period),
          ),
      ),
  );
});
const growthFields = [
  ["initial_weight_kg", "初始体重", "kg"],
  ["final_weight_kg", "期末体重", "kg"],
  ["adg_kg_head_day", "平均日增重", "kg/头/天"],
  ["total_feed_kg", "同期总耗料", "kg"],
  ["total_gain_kg", "同期总增重", "kg"],
  ["feed_gain_ratio", "料肉比", "kg/kg"],
];
function scope(c) {
  const a = c.arguments || {};
  return [
    a.batch_id ||
      a.house_id ||
      (a.pig_ids || []).join("、") ||
      (c.result.temporary ? "用户临时日粮" : ""),
    a.start && `${a.start} → ${a.end}`,
    a.split && `分界 ${a.split}`,
    a.parity_min && `第${a.parity_min}至${a.parity_max}胎`,
    a.weight_kg != null && `${a.weight_kg}kg`,
    a.stage,
    a.conditions,
  ]
    .filter(Boolean)
    .join(" · ");
}
function growthParts(c) {
  return c.name === "compare_growth_periods"
    ? [
        { label: "前一周期", ...c.result.previous },
        { label: "当前周期", ...c.result.current },
      ]
    : c.name === "analyze_growth"
      ? [{ label: "分析周期", ...c.result }]
      : [];
}
const growthConfig = {
  object: "batch_id",
  time: "date",
  trend: ["avg_weight_kg"],
  fields: [{ key: "avg_weight_kg", label: "平均体重（kg）" }],
};
const envConfig = {
  object: "house_id",
  time: "observed_at",
  trend: ["temperature_c", "humidity_pct", "ammonia_ppm", "co2_ppm"],
  fields: [
    { key: "temperature_c", label: "温度（℃）" },
    { key: "humidity_pct", label: "湿度（%）" },
    { key: "ammonia_ppm", label: "氨气（ppm）" },
    { key: "co2_ppm", label: "二氧化碳（ppm）" },
  ],
};
function limits(c) {
  return [
    ...new Set([
      ...(c.result.limitations || []),
      ...(c.result.missing_information || []).map(
        (x) => "缺少：" + (labels[x] || x),
      ),
      ...(c.name === "compare_growth_periods"
        ? [
            ...c.result.previous.limitations,
            ...c.result.current.limitations,
            c.result.note,
          ]
        : []),
    ]),
  ];
}
</script>
<template>
  <section v-if="calls.length" class="decision-metrics">
    <div class="section-heading">
      <h2>实际工具数据</h2>
      <p class="muted small">
        按本次用户输入后取得的结果展示；不同对象和周期分开列出，先前结果可在执行详情中查看。
      </p>
    </div>
    <article v-for="c in calls" :key="c.tool_call_id" class="panel tool-data">
      <h3>{{ names[c.name] }}</h3>
      <p class="data-scope">{{ scope(c) }}</p>
      <template v-if="c.name.includes('nutrition')"
        ><div class="metric-cards">
          <div
            v-for="(stat, key) in c.result.metrics"
            :key="key"
            class="metric-card"
          >
            <span>{{ labels[key] || key }}</span
            ><strong
              >{{ fmt(stat.mean) }} <small>{{ stat.unit }}</small></strong
            ><small>有效记录 {{ stat.count }} 条</small>
          </div>
          <div class="metric-card">
            <span>已记录总耗料</span
            ><strong
              >{{ fmt(c.result.observed_total_feed_kg) }}
              <small>kg</small></strong
            >
          </div>
        </div></template
      >
      <template v-if="c.name === 'analyze_environment'"
        ><table class="decision-table">
          <thead>
            <tr>
              <th>采样指标</th>
              <th>平均值</th>
              <th>采样最低</th>
              <th>采样最高</th>
              <th>有效样本</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(s, key) in c.result.statistics" :key="key">
              <th>{{ labels[key] }}（{{ s.unit }}）</th>
              <td>{{ fmt(s.mean) }}</td>
              <td>{{ fmt(s.min) }}</td>
              <td>{{ fmt(s.max) }}</td>
              <td>{{ s.count }}</td>
            </tr>
          </tbody>
        </table>
        <TrendChart
          v-if="c.result.trend?.length"
          :rows="c.result.trend"
          :config="envConfig"
      /></template>
      <div v-if="c.result.comparisons" class="comparison-block">
        <h4>适用参考比较</h4>
        <div
          v-for="(item, key) in c.result.comparisons"
          :key="key"
          class="reference-comparison"
        >
          <strong
            >{{ labels[key] || key }}：{{ fmt(item.actual_mean) }}
            {{ item.unit }}</strong
          ><el-tag
            size="small"
            :type="item.judgment === 'not_evaluated' ? 'info' : 'warning'"
            >{{ judgments[item.judgment] || item.judgment }}</el-tag
          >
          <p v-if="item.judgment !== 'not_evaluated'">
            参考{{ item.target != null ? "目标" : "范围" }}：{{
              item.target != null
                ? fmt(item.target)
                : `${fmt(item.lower)} ～ ${fmt(item.upper)}`
            }}
            {{ item.unit
            }}<span v-if="item.difference != null">
              · 差值 {{ fmt(item.difference) }} {{ item.difference_unit }}</span
            ><span v-if="c.name === 'analyze_environment'">
              · 低于参考 {{ item.below_count }} 个 / 高于参考
              {{ item.above_count }} 个（有效 {{ item.valid_count }} 个）</span
            >
          </p>
          <p v-else>{{ item.reason || item.reference.message }}</p>
          <p class="muted small">
            {{ item.reference.matches?.map((r) => r.standard_id).join("、") }}
            {{ item.reference.note }}
          </p>
        </div>
      </div>
      <template v-if="c.name === 'compare_reproduction'"
        ><p class="muted small">
          繁殖表型统计，不是遗传育种值；各个体使用同一胎次范围。
        </p>
        <table class="decision-table">
          <thead>
            <tr>
              <th>种母猪</th>
              <th>记录数</th>
              <th>平均总产仔（头/胎）</th>
              <th>平均活仔（头/胎）</th>
              <th>平均断奶（头/胎）</th>
              <th>产活仔率（%）</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in c.result.table" :key="r.pig.pig_id">
              <th>{{ r.pig.pig_id }}</th>
              <td>{{ r.record_count }}</td>
              <td>
                {{ fmt(r.total_born.mean) }}（n={{ r.total_born.count }}）
              </td>
              <td>
                {{ fmt(r.born_alive.mean) }}（n={{ r.born_alive.count }}）
              </td>
              <td>{{ fmt(r.weaned.mean) }}（n={{ r.weaned.count }}）</td>
              <td>{{ fmt(r.born_alive_rate_pct) }}</td>
            </tr>
          </tbody>
        </table>
        <p
          v-for="r in c.result.table.filter((r) => r.limitations.length)"
          :key="r.pig.pig_id"
          class="data-limit"
        >
          {{ r.pig.pig_id }}：{{ r.limitations.join("；") }} 缺失胎次：{{
            r.missing_parities.join("、") || "无"
          }}
        </p></template
      >
      <template v-if="growthParts(c).length"
        ><table class="decision-table">
          <thead>
            <tr>
              <th>指标</th>
              <th v-for="g in growthParts(c)" :key="g.label">
                {{ g.label
                }}<small
                  >{{ g.period.start_end_of_day }}末 →
                  {{ g.period.end_end_of_day }}末（{{
                    g.period.days
                  }}天）</small
                >
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="[key, label, unit] in growthFields" :key="key">
              <th>{{ label }}（{{ unit }}）</th>
              <td v-for="g in growthParts(c)" :key="g.label">
                {{ fmt(g[key]) }}
              </td>
            </tr>
            <tr>
              <th>日均采食（kg/头/天）</th>
              <td v-for="g in growthParts(c)" :key="g.label">
                {{ fmt(g.feed_kg_per_head_day?.mean) }}
              </td>
            </tr>
          </tbody>
        </table>
        <div v-for="g in growthParts(c)" :key="g.label">
          <p class="muted small">
            {{ g.label }} · 耗料范围 {{ g.period.feed_start || "无" }} 至
            {{ g.period.feed_end }} ·
            {{ g.fixed_group_basis || "群体连续性未确认" }}
          </p>
          <TrendChart
            v-if="g.growth_trend?.length"
            :config="growthConfig"
            :rows="g.growth_trend"
          /></div
      ></template>
      <template v-if="c.name === 'estimate_market_days'"
        ><div class="metric-cards">
          <div
            v-for="[key, label, unit] in [
              ['current_weight_kg', '当前体重', 'kg'],
              ['target_weight_kg', '目标体重', 'kg'],
              ['recent_adg_kg_head_day', '近期日增重', 'kg/头/天'],
              ['estimated_days', '预计所需天数', '天'],
            ]"
            :key="key"
            class="metric-card"
          >
            <span>{{ label }}</span
            ><strong
              >{{ fmt(c.result[key]) }} <small>{{ unit }}</small></strong
            >
          </div>
        </div>
        <p class="data-limit">
          {{ c.result.reason }} {{ c.result.assumption }}
        </p></template
      >
      <ul v-if="limits(c).length" class="data-limits">
        <li v-for="note in limits(c)" :key="note">{{ note }}</li>
      </ul>
    </article>
  </section>
</template>

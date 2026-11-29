<script setup>
import { computed, ref } from "vue";
import TrendChart from "./TrendChart.vue";
const props = defineProps({ task: Object });
import { selectResults } from "./decisionResults";
const detailsOpen = ref(false);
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
      ? new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(v)
      : v;
const selection = computed(() => selectResults(props.task));
const calls = computed(() => selection.value.active);
const allDetails = computed(() => [...calls.value, ...selection.value.historical.map(c => ({...c, historical: true}))]);
// Main display chooses one explicit scope per domain; all other scopes stay labelled in details.
const featured = computed(() => {
  const map = new Map();
  for (const c of calls.value) {
    const kind = c.name.includes("nutrition") ? "nutrition" : c.name === "analyze_environment" ? "environment" : c.name === "compare_reproduction" ? "breeding" : c.name === "estimate_market_days" ? "market" : "production";
    const end = x => { const r = x?.result?.current || x?.result?.growth_basis || x?.result || {}; return r.period?.end_end_of_day || r.period?.end || x?.arguments?.end || ""; };
    if (!map.has(kind) || end(c) >= end(map.get(kind))) map.set(kind, c);
  }
  return map;
});
function card(label, value, unit, c, note = "") {
  const r = c.result.current || c.result.growth_basis || c.result;
  const p = r.period || {}, a = c.arguments || {};
  const identifier = r.object?.batch_id || r.batch?.batch_id || r.house?.house_id || a.batch_id || a.house_id || "临时日粮";
  const start = p.start_end_of_day || p.start || a.start, end = p.end_end_of_day || p.end || a.end;
  return {label, value, unit, scope: [identifier, start && `${start} → ${end}`, c.retained && "沿用前序"].filter(Boolean).join(" · "), note};
}
const cards = computed(() => {
  const f = featured.value, groups = [];
  const n = f.get("nutrition"), e = f.get("environment"), g = f.get("production"), m = f.get("market");
  if (g || m) {
    const c = g || m, r = g ? g.result.current || g.result : m.result.growth_basis || {};
    groups.push([
      card("平均日增重", r.adg_kg_head_day ?? m?.result.recent_adg_kg_head_day, "kg/头/天", c),
      card("料肉比", r.feed_gain_ratio, "kg/kg", c),
      card("期末体重", r.final_weight_kg ?? m?.result.current_weight_kg, "kg", c),
      m ? card("达到目标体重", m.result.estimated_days, "天", m, `目标 ${fmt(m.result.target_weight_kg)}kg · 近期日增重不变假设`) : card("日均采食量", r.feed_kg_per_head_day?.mean, "kg/头/天", c),
    ]);
  }
  if (n) {
    const r = n.result, cp = r.comparisons?.crude_protein_pct;
    groups.push([
      card("日均粗蛋白摄入", r.metrics?.crude_protein_g_head_day?.mean, "g/头/天", n),
      card("单头日均采食量", r.metrics?.feed_kg_per_head_day?.mean, "kg/头/天", n),
      card("日均总赖氨酸摄入", r.metrics?.total_lysine_g_head_day?.mean, "g/头/天", n),
      card("日粮粗蛋白", r.metrics?.crude_protein_pct?.mean, "%", n, cp?.target != null ? `参考目标 ${fmt(cp.target)}% · ${judgments[cp.judgment]}` : "适用参考见详细数据"),
    ]);
  }
  if (e) {
    const r=e.result, t=r.statistics?.temperature_c, cp=r.comparisons?.temperature_c;
    groups.push([
      card("平均温度", t?.mean, "℃", e),
      card("采样最高温度", t?.max, "℃", e),
      card("采样最高湿度", r.statistics?.humidity_pct?.max, "%", e),
      card("温度异常样本", cp?.judgment !== "not_evaluated" && cp?.valid_count != null ? (cp.above_count || 0)+(cp.below_count || 0) : null, "个", e, cp?.valid_count != null ? `有效 ${cp.valid_count} 个 · 参考 ${fmt(cp.lower)}～${fmt(cp.upper)}℃` : "适用条件不足或无匹配参考"),
    ]);
  }
  if (groups.length === 1) return n ? [groups[0][1], groups[0][0], ...groups[0].slice(2)] : groups[0];
  // Across domains take one per domain first, then fill to four, keeping each source scope.
  return [...groups.map(g => g[0]), ...groups.flatMap(g => g.slice(1))].slice(0, 4);
});
const visuals = computed(() => {
  const f=featured.value, list=[];
  for (const key of ["production", "breeding", "environment", "nutrition"]) if (f.has(key)) list.push({kind:key, call:f.get(key)});
  return list.slice(0,2);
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
    c.result.batch_id && !a.batch_id && c.result.batch_id,
    c.retained && "沿用前序同范围结果",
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
  <section v-if="calls.length" class="decision-overview">
    <div class="overview-heading"><h2>关键指标</h2><span class="muted small">真实工具结果 · 按对象与周期区分</span></div>
    <div v-if="cards.length" class="metric-cards core-metrics">
      <div v-for="c in cards" :key="c.label + c.scope" class="metric-card" :title="c.scope">
        <span>{{ c.label }}</span><strong>{{ fmt(c.value) }} <small>{{ c.unit }}</small></strong>
        <small v-if="c.note">{{ c.note }}</small><small class="metric-scope">{{ c.scope }}</small>
      </div>
    </div>
    <div class="primary-visuals" :class="{ dual: visuals.length > 1 }">
      <article v-for="v in visuals" :key="v.kind" class="panel primary-visual">
        <h3>{{ names[v.call.name] }}</h3><p class="data-scope">{{ scope(v.call) }}</p>
        <table v-if="v.kind === 'production'" class="decision-table compact-table">
          <thead><tr><th>指标</th><th v-for="g in growthParts(v.call)" :key="g.label">{{ g.label }}<small>{{ g.period.start_end_of_day }} → {{ g.period.end_end_of_day }}</small></th></tr></thead>
          <tbody><tr v-for="[key,label,unit] in growthFields.filter(f => ['adg_kg_head_day','feed_gain_ratio','final_weight_kg'].includes(f[0]))" :key="key"><th>{{ label }}<span class="table-unit">（{{ unit }}）</span></th><td v-for="g in growthParts(v.call)" :key="g.label">{{ fmt(g[key]) }}</td></tr></tbody>
        </table>
        <table v-else-if="v.kind === 'breeding'" class="decision-table compact-table">
          <thead><tr><th>母猪</th><th>记录数</th><th>平均总仔</th><th>平均活仔</th><th>平均断奶</th></tr></thead>
          <tbody><tr v-for="r in v.call.result.table" :key="r.pig.pig_id"><th>{{ r.pig.pig_id }}</th><td>{{ r.record_count }}</td><td>{{ fmt(r.total_born.mean) }}</td><td>{{ fmt(r.born_alive.mean) }}</td><td>{{ fmt(r.weaned.mean) }}</td></tr></tbody>
        </table>
        <TrendChart v-else-if="v.kind === 'environment' && v.call.result.trend?.length" compact :rows="v.call.result.trend" :config="envConfig" />
        <table v-else-if="v.kind === 'nutrition'" class="decision-table compact-table">
          <thead><tr><th>日粮指标</th><th>实际值</th><th>参考目标 / 范围</th><th>判断</th></tr></thead>
          <tbody><tr v-for="(item,key) in v.call.result.comparisons" :key="key"><th>{{ labels[key] }}</th><td>{{ fmt(item.actual_mean) }} {{ item.unit }}</td><td>{{ item.judgment === 'not_evaluated' ? '无适用参考' : item.target != null ? fmt(item.target) : `${fmt(item.lower)}～${fmt(item.upper)}` }}<span v-if="item.judgment !== 'not_evaluated'"> {{ item.unit }}</span></td><td>{{ judgments[item.judgment] }}</td></tr></tbody>
        </table>
      </article>
    </div>
  </section>
  <slot />
  <details v-if="allDetails.length" class="panel metric-details" @toggle="detailsOpen = $event.target.open">
    <summary>详细指标、其他周期及原始数据（{{ allDetails.length }} 组）</summary>
    <div v-if="detailsOpen" class="decision-metrics">
    <article v-for="c in allDetails" :key="c.tool_call_id || c.index" class="tool-data">
      <p v-if="c.historical" class="data-limit">前序结果 · 未确认适用于本轮条件，仅供回看，不计入上方核心指标。</p>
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
      <details class="raw-data"><summary>完整工具返回数据</summary><pre class="snippet">{{ JSON.stringify(c.result, null, 2) }}</pre></details>
    </article>
    </div>
  </details>
</template>

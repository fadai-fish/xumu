<script setup>
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";
import * as echarts from "echarts/core";
import { LineChart, BarChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
echarts.use([
  LineChart,
  BarChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  CanvasRenderer,
]);
const props = defineProps({ rows: Array, config: Object, compact: Boolean });
const chartEl = ref(),
  metric = ref(props.config.trend[0]);
let chart, observer;
const field = computed(() =>
  props.config.fields.find((f) => f.key === metric.value),
);
function render() {
  if (!chart) return;
  const time =
    props.config.time === "farrow_date" ? "parity" : props.config.time;
  const xs = [...new Set(props.rows.map((r) => r[time]))].sort((a, b) =>
    typeof a === "number" ? a - b : String(a).localeCompare(String(b)),
  );
  const ids = [...new Set(props.rows.map((r) => r[props.config.object]))];
  chart.setOption(
    {
      color: ["#267b5d", "#bf934b", "#5185af", "#9468a0"],
      tooltip: { trigger: "axis" },
      legend: { type: "scroll", bottom: 0 },
      grid: props.compact ? { left: 42, right: 12, top: 16, bottom: 50 } : { left: 65, right: 30, top: 30, bottom: 85 },
      xAxis: {
        type: "category",
        name: time === "parity" ? "胎次" : "",
        data: xs,
        axisLabel: props.compact ? { formatter: value => String(value).replace(/^\d{4}-/, ""), fontSize: 10, hideOverlap: true } : {},
      },
      yAxis: { type: "value", scale: true },
      series: ids.map((id) => ({
        name: id,
        type: time === "parity" ? "bar" : "line",
        connectNulls: false,
        symbolSize: 6,
        data: xs.map(
          (x) =>
            props.rows.find(
              (r) => r[props.config.object] === id && r[time] === x,
            )?.[metric.value] ?? null,
        ),
      })),
    },
    true,
  );
}
onMounted(() => {
  chart = echarts.init(chartEl.value);
  observer = new ResizeObserver(() => chart.resize());
  observer.observe(chartEl.value);
  render();
});
watch(
  () => [props.rows, metric.value],
  () => nextTick(render),
  { deep: true },
);
onBeforeUnmount(() => {
  observer?.disconnect();
  chart?.dispose();
});
</script>
<template>
  <section class="trend" :class="{ compact }">
    <div class="row">
      <div v-if="!compact">
        <h3>记录趋势</h3>
        <p class="muted">
          {{ field?.label }} · 与当前表格使用同一筛选范围，每个对象单独展示
        </p>
      </div>
      <el-select v-model="metric" aria-label="趋势指标" class="metric-select"
        ><el-option
          v-for="key in config.trend"
          :key="key"
          :value="key"
          :label="config.fields.find((f) => f.key === key).label"
      /></el-select>
    </div>
    <div
      ref="chartEl"
      class="chart"
      role="img"
      :aria-label="`${field?.label}趋势图，${rows.length}条记录`"
    ></div>
    <p v-if="!rows.length" class="muted">当前范围没有记录，暂无趋势数据。</p>
  </section>
</template>

<script setup>
import { nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue';
import * as echarts from 'echarts/core';
import { BarChart, LineChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);
const props = defineProps({ item: { type: Object, required: true }, active: { type: Boolean, default: true } });
const element = ref(null);
let chart, observer, unmounted = false;
const withUnit = (label, unit) => unit && !label.includes(unit) ? `${label} (${unit})` : label;
const number = value => value == null ? '—' : new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 3 }).format(value);
function dispose() { observer?.disconnect(); observer = null; chart?.dispose(); chart = null; }
function render() {
  if (unmounted || !props.active || !element.value) { dispose(); return; }
  if (!chart) {
    chart = echarts.init(element.value);
    observer = new ResizeObserver(() => { if (element.value?.clientWidth) chart?.resize(); });
    observer.observe(element.value);
  }
  const item = props.item;
  chart.setOption({
    color: ['#267b5d', '#c18b36', '#5185af', '#9468a0', '#bd6c62', '#6e8f4e'],
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true, valueFormatter: number },
    legend: { type: 'scroll', bottom: 0, textStyle: { fontSize: 11 } },
    grid: { left: 78, right: item.axes.length === 2 ? 78 : 24, top: 25, bottom: 65 },
    xAxis: { type: 'category', data: item.categories, axisLabel: { hideOverlap: true, fontSize: 11 } },
    yAxis: item.axes.map((a, i) => ({ type: 'value', position: i ? 'right' : 'left',
      name: withUnit(a.label, a.unit || '单位未确认'), nameLocation: 'middle', nameGap: 52,
      nameRotate: i ? -90 : 90, nameTextStyle: { fontSize: 11 }, scale: item.type === 'line',
      splitLine: { show: i === 0, lineStyle: { color: '#e7eee9' } } })),
    series: item.series.map(s => ({ type: item.type, name: withUnit(s.label, s.unit),
      yAxisIndex: s.axis, data: s.values, connectNulls: false, symbolSize: 5, barMaxWidth: 48 })),
  }, true);
}
onMounted(() => nextTick(render));
watch(() => [props.item, props.active], () => nextTick(render), { deep: true });
onBeforeUnmount(() => { unmounted = true; dispose(); });
</script>
<template><div ref="element" class="dynamic-chart" role="img" :aria-label="`${item.title}；${item.categories.length}组数据；${item.axes.map(a => `${a.label} ${a.unit || '单位未确认'}`).join('；')}`"></div></template>
<style scoped>.dynamic-chart { height: 300px; width: 100%; min-width: 0; }</style>

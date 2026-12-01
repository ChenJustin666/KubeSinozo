<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch
} from "vue";
import echarts from "@/plugins/echarts";
import type { MetricSeries } from "@/api/app-monitor";

const props = defineProps<{
  title: string;
  unit?: string;
  series: MetricSeries[];
  error?: string;
  loading?: boolean;
  start: number;
  end: number;
}>();
const chartSeries = computed(() =>
  Array.isArray(props.series) ? props.series : []
);
const host = ref<HTMLDivElement>();
let chart: ReturnType<typeof echarts.init>;
let observer: ResizeObserver;
const hasData = computed(() =>
  chartSeries.value.some(s =>
    s.values?.some(p => Number.isFinite(Number(p[1])))
  )
);

function draw() {
  if (!host.value) return;
  if (!chart) chart = echarts.init(host.value);
  chart.setOption(
    {
      color: ["#409eff", "#16a085", "#e6a23c", "#e05d6f", "#746bc4", "#527c86"],
      animation: false,
      tooltip: { trigger: "axis", confine: true, renderMode: "richText" },
      legend: { type: "scroll", bottom: 0, textStyle: { color: "#808898" } },
      grid: { left: 65, right: 20, top: 25, bottom: 65 },
      xAxis: { type: "time", min: props.start * 1000, max: props.end * 1000 },
      yAxis: {
        type: "value",
        name: props.unit || "",
        splitLine: { lineStyle: { color: "#e7eaf0", type: "dashed" } }
      },
      dataZoom: [{ type: "inside" }],
      series: chartSeries.value.map(s => ({
        name:
          Object.entries(s.metric)
            .filter(([k]) => k !== "__name__")
            .map(([k, v]) => `${k}=${v}`)
            .join(" · ") || props.title,
        type: "line",
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: 1.8 },
        data: (s.values || []).map(([t, v]) => [
          t * 1000,
          Number.isFinite(Number(v)) ? Number(v) : null
        ])
      }))
    },
    true
  );
  chart.resize();
}

watch(
  () => [props.series, props.start, props.end],
  () => nextTick(draw)
);
onMounted(() => {
  draw();
  observer = new ResizeObserver(() => chart?.resize());
  if (host.value) observer.observe(host.value);
});
onBeforeUnmount(() => {
  observer?.disconnect();
  chart?.dispose();
});
</script>

<template>
  <section v-loading="loading" class="metric-chart">
    <h3>
      {{ title }} <small>{{ unit }}</small>
    </h3>
    <div
      ref="host"
      class="plot"
      :class="{ invisible: !hasData || error }"
      role="img"
      :aria-label="title"
    />
    <div
      v-if="!loading && (error || !hasData)"
      class="empty"
      :class="{ failed: error }"
    >
      {{ error || "暂无该指标" }}
    </div>
  </section>
</template>

<style scoped>
.metric-chart {
  position: relative;
  min-width: 0;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
h3 {
  margin: 18px 16px 0;
  font-size: 14px;
  font-weight: 600;
}
small {
  margin-left: 6px;
  font-size: 12px;
  font-weight: 400;
  color: var(--el-text-color-secondary);
}
.plot {
  height: 280px;
  width: 100%;
}
.invisible {
  visibility: hidden;
}
.empty {
  position: absolute;
  inset: 55px 20px 30px;
  display: grid;
  place-content: center;
  text-align: center;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.failed {
  color: var(--el-color-danger);
}
</style>

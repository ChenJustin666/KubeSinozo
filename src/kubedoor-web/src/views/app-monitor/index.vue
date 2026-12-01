<script setup lang="ts">
import {
  computed,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  watch
} from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  Refresh,
  Download,
  Plus,
  Delete,
  Search
} from "@element-plus/icons-vue";
import { getPromEnv } from "@/api/monit";
import {
  monitorRequest,
  type MetricSeries,
  type MonitorPanel,
  type MonitorTarget
} from "@/api/app-monitor";
import { useSearchStoreHook } from "@/store/modules/search";
import MetricChart from "./MetricChart.vue";

defineOptions({ name: "AppMonitor" });
const route = useRoute();
const router = useRouter();
const searchStore = useSearchStoreHook();
const scope = reactive({ env: "", namespace: "", deployment: "", pod: "" });
const envs = ref<string[]>([]);
const targets = ref<MonitorTarget[]>([]);
const panels = ref<MonitorPanel[]>([]);
const tab = ref("overview");
const range = ref(3600);
const customRange = ref<[Date, Date]>();
const autoRefresh = ref(false);
const loading = ref(false);
const error = ref("");
const updatedAt = ref("");
const windowStart = ref(0);
const windowEnd = ref(0);
const step = ref(30);
const metricNames = ref<string[]>([]);
const metric = ref("");
const mode = ref("raw");
const series = ref<MetricSeries[]>([]);
const labelSets = ref<Record<string, string>[]>([]);
const filters = ref<{ key: string; value: string }[]>([]);
const page = ref(1);
const targetPage = ref(1);
let controller: AbortController;
let version = 0;
let timer: ReturnType<typeof setInterval>;
let mounted = false;

const namespaces = computed(() =>
  [...new Set(targets.value.map(t => t.namespace))].sort()
);
const deployments = computed(() =>
  [
    ...new Set(
      targets.value
        .filter(t => t.namespace === scope.namespace)
        .map(t => t.deployment)
        .filter(Boolean)
    )
  ].sort()
);
const podNames = computed(() =>
  [
    ...new Set(
      targets.value
        .filter(
          t =>
            t.namespace === scope.namespace &&
            (!scope.deployment || t.deployment === scope.deployment)
        )
        .map(t => t.pod)
    )
  ].sort()
);
const scopedTargets = computed(() =>
  targets.value.filter(
    t =>
      t.namespace === scope.namespace &&
      (!scope.deployment || t.deployment === scope.deployment) &&
      (!scope.pod || t.pod === scope.pod)
  )
);
const currentPanels = computed(() =>
  panels.value.filter(
    p =>
      p.group === tab.value ||
      (tab.value === "overview" && ["heap", "gc_time"].includes(p.id))
  )
);
const failedPanels = computed(() => panels.value.filter(p => p.error).length);
const summaries = computed(() =>
  ["targets", "qps", "errors", "latency", "p95", "cpu"].map(id => {
    const panel = panels.value.find(p => p.id === id);
    const values = (panel?.current || [])
      .map(s => Number(s.value?.[1]))
      .filter(Number.isFinite);
    let value = values.length ? format(Math.max(...values)) : "--";
    if (id === "targets" && values.length)
      value = `${values.filter(v => v === 1).length} / ${values.length}`;
    return {
      id,
      title:
        panel?.title ||
        {
          targets: "采集成功 / 目标 Pod",
          qps: "HTTP 请求速率",
          errors: "HTTP 5xx 错误率",
          latency: "HTTP 平均耗时",
          p95: "HTTP P95 耗时",
          cpu: "最高进程 CPU"
        }[id],
      value: panel?.error ? "查询失败" : value,
      unit: panel?.unit || "",
      danger: id === "targets" && values.some(v => v === 0)
    };
  })
);
const labelKeys = computed(() =>
  [...new Set(labelSets.value.flatMap(s => Object.keys(s)))]
    .filter(k => k !== "__name__")
    .sort()
);
const labelValues = (key: string) =>
  [
    ...new Set(labelSets.value.map(s => s[key]).filter(v => v !== undefined))
  ].sort();
const sampleRows = computed(() =>
  series.value.flatMap((s, i) =>
    (s.values || []).map(([timestamp, value]) => ({
      id: `${i}-${timestamp}`,
      time: new Date(timestamp * 1000).toLocaleString(),
      timestamp,
      value,
      labels: JSON.stringify(s.metric)
    }))
  )
);
const pageRows = computed(() =>
  sampleRows.value.slice((page.value - 1) * 50, page.value * 50)
);

function format(n: number) {
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function messageFor(exc: unknown) {
  const e = exc as {
    response?: { data?: { message?: string } };
    message?: string;
  };
  return e.response?.data?.message || e.message || "监控数据加载失败";
}

function applyRoute() {
  for (const key of Object.keys(scope) as (keyof typeof scope)[]) {
    scope[key] =
      typeof route.query[key] === "string" ? (route.query[key] as string) : "";
  }
  scope.env ||= searchStore.env || envs.value[0] || "";
}

async function refresh(discovery = false) {
  controller?.abort();
  controller = new AbortController();
  const signal = controller.signal;
  const run = ++version;
  loading.value = true;
  error.value = "";
  updatedAt.value = "";
  panels.value = [];
  series.value = [];
  page.value = 1;
  targetPage.value = 1;
  try {
    if (!scope.env) return;
    if (!range.value && (!customRange.value || customRange.value.length !== 2))
      throw new Error("请选择起止时间");
    const end = range.value
      ? Math.floor(Date.now() / 1000)
      : Math.floor(customRange.value![1].getTime() / 1000);
    const start = range.value
      ? end - range.value
      : Math.floor(customRange.value![0].getTime() / 1000);
    windowStart.value = start;
    windowEnd.value = end;
    if (discovery) {
      targets.value = [];
      const response = await monitorRequest<MonitorTarget[]>(
        "options",
        { env: scope.env, start, end },
        signal
      );
      if (run !== version) return;
      targets.value = Array.isArray(response.data) ? response.data : [];
      if (!scope.namespace) scope.namespace = namespaces.value[0] || "";
    }
    if (!scope.namespace) return;
    searchStore.setEnv(scope.env);
    const params = { ...scope, start, end };
    if (tab.value === "metrics") {
      const names = await monitorRequest<string[]>("metrics", params, signal);
      if (run !== version) return;
      metricNames.value = Array.isArray(names.data) ? names.data : [];
      if (!metric.value || !metricNames.value.includes(metric.value)) {
        metric.value = metricNames.value[0] || "";
        filters.value = [];
      }
      if (!metric.value) return;
      const labels = Object.fromEntries(
        filters.value.filter(f => f.key).map(f => [f.key, f.value])
      );
      const [metadata, values] = await Promise.all([
        monitorRequest<Record<string, string>[]>(
          "series",
          { ...params, metric: metric.value, labels: JSON.stringify(labels) },
          signal
        ),
        monitorRequest<MetricSeries[]>(
          "metric",
          {
            ...params,
            metric: metric.value,
            mode: mode.value,
            labels: JSON.stringify(labels)
          },
          signal
        )
      ]);
      if (run !== version) return;
      labelSets.value = Array.isArray(metadata.data) ? metadata.data : [];
      series.value = Array.isArray(values.data) ? values.data : [];
      step.value = values.step;
    } else {
      const result = await monitorRequest<MonitorPanel[]>(
        "dashboard",
        params,
        signal
      );
      if (run !== version) return;
      panels.value = Array.isArray(result.data)
        ? result.data.map(panel => ({
            ...panel,
            series: Array.isArray(panel.series) ? panel.series : [],
            current: Array.isArray(panel.current) ? panel.current : []
          }))
        : [];
      step.value = result.step;
    }
    updatedAt.value = new Date().toLocaleTimeString();
  } catch (exc) {
    if (!signal.aborted && run === version) error.value = messageFor(exc);
  } finally {
    if (run === version) loading.value = false;
  }
}

function scopeChanged(level: string) {
  if (level === "env") scope.namespace = "";
  if (["env", "namespace"].includes(level)) scope.deployment = "";
  if (level !== "pod") scope.pod = "";
  metric.value = "";
  metricNames.value = [];
  labelSets.value = [];
  filters.value = [];
  void refresh(level === "env");
}

function metricChanged() {
  filters.value = [];
  labelSets.value = [];
  void refresh();
}

function switchTab() {
  void refresh();
}

function targetStatus(pod: string) {
  const panel = panels.value.find(p => p.id === "targets");
  if (panel?.error) return { text: "查询失败", type: "danger" as const };
  const value = panel?.current.find(s => s.metric.pod === pod)?.value?.[1];
  return value === "1"
    ? { text: "采集正常", type: "success" as const }
    : value === "0"
      ? { text: "采集失败", type: "danger" as const }
      : { text: "该时刻无数据", type: "info" as const };
}

function exportCsv() {
  const cell = (v: unknown) => `"${String(v).replace(/"/g, '""')}"`;
  const text = [
    "timestamp,time,value,labels",
    ...sampleRows.value.map(r =>
      [r.timestamp, r.time, r.value, r.labels].map(cell).join(",")
    )
  ].join("\n");
  const url = URL.createObjectURL(
    new Blob(["\uFEFF", text], { type: "text/csv;charset=utf-8" })
  );
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${metric.value}-${windowStart.value}.csv`;
  anchor.click();
  URL.revokeObjectURL(url);
}

function selectPod(pod: string) {
  scope.pod = pod;
  tab.value = "overview";
  void refresh();
}

watch(
  () => route.query,
  () => {
    if (!mounted || route.path !== "/app-monitor/index") return;
    applyRoute();
    filters.value = [];
    void refresh(true);
  }
);

onMounted(async () => {
  try {
    const response = await getPromEnv();
    envs.value = (response.data || []).map(row =>
      Array.isArray(row) ? String(row[0]) : String(row)
    );
  } catch (exc) {
    error.value = messageFor(exc);
  }
  mounted = true;
  applyRoute();
  if (scope.env && !envs.value.includes(scope.env))
    envs.value.unshift(scope.env);
  if (scope.env) await refresh(true);
  timer = setInterval(() => {
    if (autoRefresh.value && range.value && !loading.value && !document.hidden)
      void refresh(true);
  }, 30000);
});
onBeforeUnmount(() => {
  mounted = false;
  ++version;
  controller?.abort();
  clearInterval(timer);
});
</script>

<template>
  <div class="app-monitor">
    <header class="page-header">
      <div>
        <h2>应用监控</h2>
        <span class="subtitle">{{
          scope.deployment || scope.namespace || scope.env || "全部应用"
        }}</span>
      </div>
      <el-button
        v-if="route.query.deployment"
        text
        @click="router.push('/resource/index')"
        >返回资源管控</el-button
      >
    </header>

    <section class="filters">
      <div class="filter-row">
        <label
          >K8S<el-select
            v-model="scope.env"
            filterable
            placeholder="选择集群"
            @change="scopeChanged('env')"
            ><el-option
              v-for="v in envs"
              :key="v"
              :label="v"
              :value="v" /></el-select
        ></label>
        <label
          >命名空间<el-select
            v-model="scope.namespace"
            filterable
            placeholder="选择命名空间"
            @change="scopeChanged('namespace')"
            ><el-option
              v-for="v in namespaces"
              :key="v"
              :label="v"
              :value="v" /></el-select
        ></label>
        <label
          >微服务<el-select
            v-model="scope.deployment"
            filterable
            clearable
            placeholder="全部微服务"
            @change="scopeChanged('deployment')"
            ><el-option
              v-for="v in deployments"
              :key="v"
              :label="v"
              :value="v" /></el-select
        ></label>
        <label
          >Pod<el-select
            v-model="scope.pod"
            filterable
            clearable
            placeholder="全部 Pod"
            @change="scopeChanged('pod')"
            ><el-option
              v-for="v in podNames"
              :key="v"
              :label="v"
              :value="v" /></el-select
        ></label>
      </div>
      <div class="time-row">
        <el-radio-group
          v-model="range"
          size="small"
          @change="range && refresh(true)"
        >
          <el-radio-button :value="900">15 分钟</el-radio-button
          ><el-radio-button :value="3600">1 小时</el-radio-button
          ><el-radio-button :value="21600">6 小时</el-radio-button
          ><el-radio-button :value="86400">24 小时</el-radio-button
          ><el-radio-button :value="0">自定义</el-radio-button>
        </el-radio-group>
        <el-date-picker
          v-if="!range"
          v-model="customRange"
          type="datetimerange"
          start-placeholder="开始时间"
          end-placeholder="结束时间"
          @change="refresh(true)"
        />
        <span class="refresh-status">{{
          loading ? "正在查询…" : updatedAt ? `更新于 ${updatedAt}` : ""
        }}</span>
        <el-switch
          v-model="autoRefresh"
          :disabled="!range"
          active-text="30 秒刷新"
        />
        <el-tooltip content="刷新"
          ><el-button
            :icon="Refresh"
            circle
            aria-label="刷新"
            :loading="loading"
            @click="refresh(true)"
        /></el-tooltip>
      </div>
    </section>

    <el-alert
      v-if="error"
      :title="error"
      type="error"
      show-icon
      :closable="false"
    />
    <el-alert
      v-else-if="failedPanels"
      :title="`${failedPanels} 个图表查询失败，可缩小筛选范围后刷新`"
      type="warning"
      show-icon
      :closable="false"
    />
    <el-empty
      v-if="!loading && !error && !scope.env"
      description="暂无可用集群"
    />
    <el-empty
      v-else-if="!loading && !error && !targets.length"
      description="所选时段未发现应用采集目标"
    />

    <template v-if="scope.namespace">
      <div v-if="tab !== 'metrics'" v-loading="loading" class="summary-row">
        <div
          v-for="item in summaries"
          :key="item.id"
          class="summary"
          :class="{ danger: item.danger }"
        >
          <span>{{ item.title }}</span
          ><strong
            >{{ item.value }} <small>{{ item.unit }}</small></strong
          >
        </div>
      </div>
      <section class="workspace">
        <el-tabs v-model="tab" @tab-change="switchTab">
          <el-tab-pane label="应用概览" name="overview" /><el-tab-pane
            label="JVM"
            name="jvm"
          /><el-tab-pane label="HTTP" name="http" /><el-tab-pane
            label="Pod 实例"
            name="pods"
          /><el-tab-pane label="全部指标" name="metrics" />
        </el-tabs>
        <div v-if="['overview', 'jvm', 'http'].includes(tab)" class="charts">
          <MetricChart
            v-for="p in currentPanels"
            :key="p.id"
            :title="p.title"
            :unit="p.unit"
            :series="p.series || []"
            :error="p.error"
            :loading="loading"
            :start="windowStart"
            :end="windowEnd"
          />
          <el-skeleton v-if="loading" :rows="8" animated class="skeleton" />
        </div>

        <template v-if="tab === 'pods'">
          <el-table
            v-loading="loading"
            :data="scopedTargets.slice((targetPage - 1) * 20, targetPage * 20)"
            stripe
          >
            <el-table-column
              prop="pod"
              label="Pod"
              min-width="250"
              show-overflow-tooltip
              ><template #default="{ row }"
                ><el-button link type="primary" @click="selectPod(row.pod)">{{
                  row.pod
                }}</el-button></template
              ></el-table-column
            >
            <el-table-column
              prop="deployment"
              label="微服务"
              min-width="180"
              show-overflow-tooltip
            />
            <el-table-column
              prop="container"
              label="容器"
              min-width="150"
              show-overflow-tooltip
            />
            <el-table-column prop="instance" label="采集地址" min-width="180" />
            <el-table-column label="采集状态" min-width="150"
              ><template #default="{ row }"
                ><el-tag :type="targetStatus(row.pod).type">{{
                  targetStatus(row.pod).text
                }}</el-tag></template
              ></el-table-column
            >
          </el-table>
          <el-pagination
            v-model:current-page="targetPage"
            :page-size="20"
            :total="scopedTargets.length"
            layout="prev, pager, next, total"
          />
        </template>

        <template v-if="tab === 'metrics'">
          <div class="metric-controls">
            <el-select
              v-model="metric"
              filterable
              placeholder="搜索指标名称"
              class="metric-select"
              @change="metricChanged"
              ><el-option
                v-for="v in metricNames"
                :key="v"
                :label="v"
                :value="v"
            /></el-select>
            <el-radio-group v-model="mode" size="small" @change="refresh()"
              ><el-radio-button value="raw">原始值</el-radio-button
              ><el-radio-button value="rate"
                >每秒速率</el-radio-button
              ></el-radio-group
            >
            <el-tooltip content="添加标签筛选"
              ><el-button
                :icon="Plus"
                circle
                aria-label="添加标签筛选"
                :disabled="!metric"
                @click="filters.push({ key: '', value: '' })"
            /></el-tooltip>
            <el-tooltip content="导出当前查询全部数据"
              ><el-button
                :icon="Download"
                circle
                aria-label="导出 CSV"
                :disabled="!series.length || loading"
                @click="exportCsv"
            /></el-tooltip>
          </div>
          <div v-for="(f, i) in filters" :key="i" class="label-filter">
            <el-select
              v-model="f.key"
              filterable
              placeholder="标签"
              @change="f.value = ''"
              ><el-option v-for="k in labelKeys" :key="k" :value="k" :label="k"
            /></el-select>
            <span>=</span>
            <el-select
              v-model="f.value"
              filterable
              allow-create
              default-first-option
              placeholder="标签值"
              ><el-option
                v-for="v in labelValues(f.key)"
                :key="v"
                :label="v || '(空值)'"
                :value="v"
            /></el-select>
            <el-button
              :icon="Delete"
              circle
              aria-label="删除标签筛选"
              @click="
                filters.splice(i, 1);
                refresh();
              "
            />
          </div>
          <el-button
            v-if="filters.length"
            :icon="Search"
            size="small"
            type="primary"
            @click="refresh()"
            >查询</el-button
          >
          <p class="data-caption">
            {{ metricNames.length }} 个指标 · {{ series.length }} 条序列 ·
            查询步长 {{ step }} 秒
          </p>
          <MetricChart
            :title="metric || '指标趋势'"
            :series="series"
            :loading="loading"
            :start="windowStart"
            :end="windowEnd"
            :error="error"
          />
          <el-table :data="pageRows" stripe height="360" empty-text="暂无数据">
            <el-table-column
              prop="time"
              label="时间"
              width="200"
            /><el-table-column
              prop="value"
              label="值"
              width="180"
            /><el-table-column
              prop="labels"
              label="完整标签"
              min-width="260"
              show-overflow-tooltip
            />
          </el-table>
          <el-pagination
            v-model:current-page="page"
            :page-size="50"
            :total="sampleRows.length"
            layout="prev, pager, next, total"
          />
        </template>
      </section>
    </template>
  </div>
</template>

<style scoped>
.app-monitor {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
  color: var(--el-text-color-primary);
}
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.page-header > div {
  min-width: 0;
}
h2 {
  display: inline;
  margin: 0 16px 0 0;
  font-size: 20px;
  font-weight: 600;
}
.subtitle {
  font-size: 13px;
  color: var(--el-text-color-secondary);
  overflow-wrap: anywhere;
}
.filters,
.workspace {
  background: var(--el-bg-color);
  padding: 16px;
  min-width: 0;
}
.filter-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}
.filter-row label {
  display: flex;
  align-items: center;
  gap: 10px;
  white-space: nowrap;
  font-size: 13px;
}
.filter-row .el-select {
  min-width: 0;
}
.time-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px;
  margin-top: 16px;
}
.refresh-status {
  margin-left: auto;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.summary-row {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  background: var(--el-bg-color);
  padding: 18px 0;
}
.summary {
  padding: 0 18px;
  border-right: 1px solid var(--el-border-color-lighter);
  min-width: 0;
}
.summary:last-child {
  border: 0;
}
.summary > span {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.summary strong {
  display: block;
  font-size: 23px;
  font-weight: 600;
  margin-top: 12px;
  overflow-wrap: anywhere;
}
.summary small {
  font-size: 12px;
  font-weight: 400;
}
.summary.danger strong {
  color: var(--el-color-danger);
}
.charts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 24px;
}
.skeleton {
  padding: 24px;
}
.metric-controls,
.label-filter {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.metric-select {
  width: min(100%, 500px);
}
.label-filter .el-select {
  width: min(100%, 260px);
}
.data-caption {
  margin: 16px 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.el-pagination {
  margin-top: 16px;
  overflow-x: auto;
}
.time-row :deep(.el-date-editor) {
  max-width: 100%;
}
@media (max-width: 1100px) {
  .filter-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .summary-row {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 20px 0;
  }
}
@media (max-width: 640px) {
  .filter-row,
  .charts {
    grid-template-columns: minmax(0, 1fr);
  }
  .summary-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .filter-row label {
    display: grid;
    grid-template-columns: 65px minmax(0, 1fr);
  }
  .refresh-status {
    margin-left: 0;
  }
  .filters,
  .workspace {
    padding: 12px;
  }
  .summary strong {
    font-size: 20px;
  }
  .time-row {
    gap: 10px;
  }
  .time-row :deep(.el-radio-button__inner) {
    padding: 8px;
  }
}
</style>

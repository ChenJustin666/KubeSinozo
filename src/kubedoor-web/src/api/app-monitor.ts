import { http } from "@/utils/http";

export interface MetricSeries {
  metric: Record<string, string>;
  values?: [number, string][];
  value?: [number, string];
}

export interface MonitorPanel {
  id: string;
  title: string;
  group: string;
  unit: string;
  query: string;
  series: MetricSeries[];
  current: MetricSeries[];
  error?: string;
}

export interface MonitorTarget {
  namespace: string;
  deployment: string;
  pod: string;
  container: string;
  instance: string;
}

export interface MonitorResponse<T> {
  success: boolean;
  data: T;
  step: number;
  start: number;
  end: number;
  message?: string;
}

export const monitorRequest = <T>(
  action: string,
  params: Record<string, string | number>,
  signal?: AbortSignal
) =>
  http.request<MonitorResponse<T>>("get", `/api/app_monitor/${action}`, {
    params,
    timeout: 180000,
    signal
  });

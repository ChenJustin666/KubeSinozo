"""Read-only application metrics, scoped to a cluster and Kubernetes workload."""

import asyncio
import json
import math
import re
import time

import aiohttp
from aiohttp import web

import utils


LABEL = re.compile(r'^[a-zA-Z_][a-zA-Z0-9_]*$')
METRIC = re.compile(r'^[a-zA-Z_:][a-zA-Z0-9_:]*$')
MAX_SERIES = 200
QUERY_SLOTS = asyncio.Semaphore(6)


def quote(value):
    return json.dumps(str(value), ensure_ascii=False)


def parameters(query):
    env = query.get('env', '')
    if not env or len(env) > 256:
        raise ValueError('请选择 K8S 集群')
    end = float(query.get('end', time.time()))
    start = float(query.get('start', end - 3600))
    if not all(math.isfinite(v) for v in (start, end)) or not 0 < end - start <= 30 * 86400:
        raise ValueError('时间范围须大于 0 且不超过 30 天')
    if start < 0 or end > time.time() + 60:
        raise ValueError('时间范围无效或位于未来')
    step = max(30, math.ceil((end - start) / 600))
    key = utils.tag_key() or 'origin_prometheus'
    if not LABEL.fullmatch(key):
        raise ValueError('集群标签配置无效')
    return env, key, start, end, step


class PromClient:
    def __init__(self, session):
        self.session = session
        self.url = (utils.prom_url() or '').rstrip('/')

    async def get(self, path, params):
        if not self.url:
            raise RuntimeError('未配置时序数据库地址')
        async with QUERY_SLOTS:
            async with self.session.get(f'{self.url}/api/v1/{path}', params=params) as response:
                if response.status != 200:
                    raise RuntimeError(f'时序数据库请求失败（HTTP {response.status}）')
                payload = await response.json()
                if payload.get('status') != 'success':
                    raise RuntimeError('时序数据库查询失败')
                if payload.get('warnings') or payload.get('isPartial'):
                    raise RuntimeError('时序数据库返回不完整数据，请缩小范围后重试')
                return payload['data']

    async def instant(self, expr, end):
        return (await self.get('query', {'query': expr, 'time': end}))['result']

    async def history(self, expr, start, end, step):
        data = await self.get('query_range', {
            'query': expr, 'start': start, 'end': end, 'step': step,
        })
        result = data['result']
        if len(result) > MAX_SERIES:
            raise ValueError(f'结果超过 {MAX_SERIES} 条序列，请缩小 Pod 或标签范围')
        return result


async def discover(client, query, params):
    env, key, start, end, _ = params
    scope = f'{key}={quote(env)}'
    if query.get('namespace'):
        scope += f',namespace={quote(query["namespace"])}'
    window = math.ceil(end - start) + 300
    targets, owners, replicas = await asyncio.gather(
        client.instant(f'last_over_time(up{{job="k8s-pods-jvm",{scope}}}[{window}s])', end),
        client.instant(f'max_over_time(kube_pod_owner{{owner_kind="ReplicaSet",{scope}}}[{window}s])', end),
        client.instant(f'max_over_time(kube_replicaset_owner{{owner_kind="Deployment",{scope}}}[{window}s])', end),
    )
    deployments = {
        (r['metric'].get('namespace'), r['metric'].get('replicaset')): r['metric'].get('owner_name', '')
        for r in replicas
    }
    pods = {
        (r['metric'].get('namespace'), r['metric'].get('pod')):
        deployments.get((r['metric'].get('namespace'), r['metric'].get('owner_name')), '')
        for r in owners
    }
    result = []
    for row in targets:
        labels = row['metric']
        namespace = labels.get('namespace', '')
        pod = labels.get('pod', '')
        if not namespace or not pod:
            continue
        result.append({
            'namespace': namespace, 'pod': pod,
            'container': labels.get('container', ''),
            'instance': labels.get('instance', ''),
            'deployment': pods.get((namespace, pod), ''),
        })
    return sorted(result, key=lambda row: (row['namespace'], row['pod'], row['instance']))


async def selector(client, query, params):
    env, key, _, _, _ = params
    namespace = query.get('namespace', '')
    if not namespace:
        raise ValueError('请选择命名空间')
    parts = [f'{key}={quote(env)}', 'job="k8s-pods-jvm"', f'namespace={quote(namespace)}']
    if query.get('deployment'):
        targets = await discover(client, query, params)
        pods = sorted({r['pod'] for r in targets if r['deployment'] == query['deployment']})
        # Empty ownership results must never broaden the query to every workload.
        parts.append('pod=~' + quote('|'.join(re.escape(p) for p in pods) if pods else 'a^'))
    if query.get('pod'):
        parts.append('pod=' + quote(query['pod']))
    return parts


def panels(parts):
    def metric(name, extra=''):
        return name + '{' + ','.join(parts) + (',' + extra if extra else '') + '}'

    def rate(name, extra=''):
        return f'rate({metric(name, extra)}[5m])'

    requests = f'sum({rate("http_server_requests_seconds_count")})'
    http_buckets = rate('http_server_requests_seconds_bucket')
    heap = metric('jvm_memory_used_bytes', 'area="heap"')
    server_errors = rate('http_server_requests_seconds_count', 'status=~"5.."')
    client_errors = rate('http_server_requests_seconds_count', 'status=~"4.."')
    heap_max = metric('jvm_memory_max_bytes', 'area="heap"')
    nonheap = metric('jvm_memory_used_bytes', 'area="nonheap"')
    definitions = [
        ('targets', '采集状态', 'overview', '', f'min by(pod) ({metric("up")})'),
        ('qps', 'HTTP 请求速率', 'overview', 'req/s', requests),
        ('errors', 'HTTP 5xx 错误率', 'overview', '%',
         f'100 * (sum({server_errors}) or ({requests} * 0)) / ({requests} > 0)'),
        ('latency', 'HTTP 平均耗时', 'overview', 'ms',
         f'1000 * sum({rate("http_server_requests_seconds_sum")}) / ({requests} > 0)'),
        ('p95', 'HTTP P95 耗时', 'overview', 'ms',
         f'1000 * histogram_quantile(0.95, sum by(le) ({http_buckets}))'),
        ('cpu', '进程 CPU', 'overview', '%', f'100 * max by(pod) ({metric("process_cpu_usage")})'),
        ('heap', 'JVM 堆已用内存', 'jvm', 'MiB', f'sum by(pod) ({heap}) / 1024 / 1024'),
        ('heap_max', 'JVM 堆上限', 'jvm', 'MiB',
         f'sum by(pod) ({heap_max} > 0) / 1024 / 1024'),
        ('nonheap', 'JVM 非堆内存', 'jvm', 'MiB',
         f'sum by(pod) ({nonheap}) / 1024 / 1024'),
        ('pools', 'JVM 内存池', 'jvm', 'MiB', f'sum by(pod,area,id) ({metric("jvm_memory_used_bytes")}) / 1024 / 1024'),
        ('threads', 'JVM 活跃线程', 'jvm', '', f'max by(pod) ({metric("jvm_threads_live_threads")})'),
        ('thread_states', 'JVM 线程状态', 'jvm', '', f'max by(pod,state) ({metric("jvm_threads_states_threads")})'),
        ('classes', 'JVM 已加载类', 'jvm', '', f'max by(pod) ({metric("jvm_classes_loaded_classes")})'),
        ('gc_count', 'GC 频率', 'jvm', '次/s', f'sum by(pod,action,cause) ({rate("jvm_gc_pause_seconds_count")})'),
        ('gc_time', 'GC 暂停耗时速率', 'jvm', 'ms/s', f'1000 * sum by(pod) ({rate("jvm_gc_pause_seconds_sum")})'),
        ('http_status', 'HTTP 状态码', 'http', 'req/s', f'sum by(status) ({rate("http_server_requests_seconds_count")})'),
        ('http_routes', 'HTTP 接口请求速率', 'http', 'req/s', f'sum by(uri,method) ({rate("http_server_requests_seconds_count")})'),
        ('http_latency', 'HTTP 接口平均耗时', 'http', 'ms',
         f'1000 * sum by(uri,method) ({rate("http_server_requests_seconds_sum")}) / (sum by(uri,method) ({rate("http_server_requests_seconds_count")}) > 0)'),
        ('p99', 'HTTP P99 耗时', 'http', 'ms', f'1000 * histogram_quantile(0.99, sum by(le) ({http_buckets}))'),
        ('client_errors', 'HTTP 4xx 请求速率', 'http', 'req/s', f'sum({client_errors})'),
    ]
    return [dict(id=i, title=t, group=g, unit=u, query=q) for i, t, g, u, q in definitions]


def metric_selector(query, parts):
    name = query.get('metric', '')
    if not METRIC.fullmatch(name):
        raise ValueError('请选择有效指标名称')
    try:
        labels = json.loads(query.get('labels', '{}'))
    except (ValueError, TypeError):
        raise ValueError('标签筛选格式无效')
    if not isinstance(labels, dict) or len(labels) > 20:
        raise ValueError('标签筛选格式无效')
    for key, value in labels.items():
        if not LABEL.fullmatch(key) or not isinstance(value, str) or len(value) > 1024:
            raise ValueError('标签筛选格式无效')
        parts = parts + [f'{key}={quote(value)}']
    return name + '{' + ','.join(parts) + '}'


async def handle(request):
    try:
        query = request.query
        params = parameters(query)
        _, _, start, end, step = params
        action = request.match_info['action']
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
            client = PromClient(session)
            if action == 'options':
                result = await discover(client, query, params)
            else:
                parts = await selector(client, query, params)
                if action == 'dashboard':
                    definitions = panels(parts)

                    async def fetch(panel):
                        try:
                            history, current = await asyncio.gather(
                                client.history(panel['query'], start, end, step),
                                client.instant(panel['query'], end),
                            )
                            return {**panel, 'series': history, 'current': current}
                        except (RuntimeError, ValueError, aiohttp.ClientError, asyncio.TimeoutError):
                            return {**panel, 'series': [], 'current': [], 'error': '查询失败或序列过多，请缩小范围后重试'}

                    result = await asyncio.gather(*(fetch(panel) for panel in definitions))
                elif action == 'metrics':
                    result = await client.get('label/__name__/values', {
                        'match[]': '{' + ','.join(parts) + '}', 'start': start, 'end': end,
                    })
                    result = sorted(result)
                elif action == 'series':
                    result = await client.get('series', {
                        'match[]': metric_selector(query, parts), 'start': start, 'end': end,
                    })
                    if len(result) > 5000:
                        raise ValueError('标签组合超过 5000 个，请选择单个 Pod 或增加标签筛选')
                elif action == 'metric':
                    expr = metric_selector(query, parts)
                    mode = query.get('mode', 'raw')
                    if mode not in ('raw', 'rate'):
                        raise ValueError('指标模式无效')
                    if mode == 'rate':
                        expr = f'rate({expr}[5m])'
                    result = await client.history(expr, start, end, step)
                else:
                    raise web.HTTPNotFound()
        return web.json_response({'success': True, 'data': result, 'step': step, 'start': start, 'end': end})
    except ValueError as exc:
        return web.json_response({'success': False, 'message': str(exc)}, status=400)
    except (RuntimeError, aiohttp.ClientError, asyncio.TimeoutError, KeyError):
        return web.json_response({'success': False, 'message': '无法读取完整监控数据，请检查时序数据库连接和采集配置'}, status=502)


def register_routes(app):
    app.router.add_get('/api/app_monitor/{action:options|dashboard|metrics|series|metric}', handle)

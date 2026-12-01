# ---- 构建阶段：编译 Python 依赖（gcc 只存在于本阶段，不进入最终镜像）----
FROM registry.cn-shenzhen.aliyuncs.com/starsl/python:3.14-alpine AS builder
WORKDIR /build
COPY src/kubedoor-master/requirements.txt .
COPY src/kubedoor-tools /tmp/kubedoor-tools
# asyncpg 在 alpine(musl) 上需要源码编译：补 gcc 与 musl 开发头
RUN sed -i 's/dl-cdn.alpinelinux.org/repo.huaweicloud.com/g' /etc/apk/repositories && \
    apk add --no-cache gcc musl-dev && \
    pip3 install -r requirements.txt /tmp/kubedoor-tools -i https://mirrors.aliyun.com/pypi/simple/ --no-cache-dir --target /build/site-packages

# ---- 运行阶段：只带依赖与代码，不再含编译工具 ----
FROM registry.cn-shenzhen.aliyuncs.com/starsl/python:3.14-alpine
WORKDIR /
COPY --from=builder /build/site-packages /usr/local/lib/python3.14/site-packages
COPY src/kubedoor-master/ /
# Grafana 看板：安装时由 kubedoor-setup 下发；升级控制端时 deploy/install.sh 经 python3 -m grafana_dashboards 重新下发
COPY src/kubedoor-setup/resources/dashboards/ /grafana-dashboards/
EXPOSE 80
CMD ["python3", "/kubedoor-master.py"]

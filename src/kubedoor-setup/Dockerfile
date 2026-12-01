# ---- 构建阶段：编译 Python 依赖（gcc/开发头只存在于本阶段）----
FROM registry.cn-shenzhen.aliyuncs.com/starsl/python:3.14-alpine AS builder
WORKDIR /build
COPY src/kubedoor-setup/requirements.txt /build/requirements.txt
# asyncpg 在 alpine(musl) 上需要源码编译：补 gcc 与 musl 开发头
RUN sed -i 's/dl-cdn.alpinelinux.org/repo.huaweicloud.com/g' /etc/apk/repositories && \
    apk add --no-cache gcc musl-dev && \
    pip install --no-cache-dir -r /build/requirements.txt -i https://mirrors.aliyun.com/pypi/simple/ --target /build/site-packages

# ---- 运行阶段：依赖 + 代码（不再含编译工具）----
FROM registry.cn-shenzhen.aliyuncs.com/starsl/python:3.14-alpine
WORKDIR /app
COPY --from=builder /build/site-packages /usr/local/lib/python3.14/site-packages

COPY src/kubedoor-setup/ /app/src/kubedoor-setup/
COPY src/kubedoor-master/auth/passwords.py /app/src/kubedoor-master/auth/passwords.py
COPY src/kubedoor-master/notify/channels.py /app/src/kubedoor-master/notify/channels.py
COPY src/kubedoor-tools/kubedoor_tools/__init__.py /app/src/kubedoor-tools/kubedoor_tools/__init__.py
COPY src/kubedoor-tools/kubedoor_tools/notify/ /app/src/kubedoor-tools/kubedoor_tools/notify/
COPY deploy/install.sh /app/deploy/install.sh

ENV PYTHONPATH=/app/src/kubedoor-setup:/app/src/kubedoor-tools \
    PYTHONUNBUFFERED=1 \
    KUBEDOOR_ROOT=/app
EXPOSE 8080
CMD ["python", "-m", "kubedoor_setup"]

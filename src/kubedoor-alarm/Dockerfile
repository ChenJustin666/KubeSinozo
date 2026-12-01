# ---- 构建阶段：编译 Python 依赖（gcc/开发头只存在于本阶段）----
FROM registry.cn-shenzhen.aliyuncs.com/starsl/python:3.14-alpine AS builder
WORKDIR /build
ADD . /build
# psycopg[c] 在 alpine(musl) 上需要编译：补 gcc、musl-dev、postgresql 开发头与 libpq
RUN sed -i 's/dl-cdn.alpinelinux.org/repo.huaweicloud.com/g' /etc/apk/repositories && \
    apk add --no-cache gcc musl-dev postgresql-dev libpq && \
    pip3 install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple/ --no-cache-dir --target /build/site-packages

# ---- 运行阶段：依赖 + libpq 运行库 + 代码 ----
FROM registry.cn-shenzhen.aliyuncs.com/starsl/python:3.14-alpine
WORKDIR /
COPY --from=builder /build/site-packages /usr/local/lib/python3.14/site-packages
# psycopg[c] 运行时链接 libpq 动态库
COPY --from=builder /usr/lib/libpq.so.5* /usr/lib/
ADD . /
EXPOSE 80
CMD ["python3", "/kubedoor-alarm.py"]

FROM python:3.12-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    PORT=38473

# ffmpeg（Alpine 版不含 mesa/LLVM，比 Debian 版小 500MB+）
# fontconfig + 文泉驿正黑：libass 渲染中文字幕必需
RUN apk add --no-cache \
      ffmpeg \
      fontconfig \
      mediainfo \
      font-wqy-zenhei \
    && fc-cache -f > /dev/null

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY config.py shots.py app.py /app/
COPY templates /app/templates

# /data 放密码与缓存，建议挂载出来
RUN mkdir -p /data/cache
VOLUME ["/data"]

EXPOSE 38473

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:38473/healthz', timeout=3).status==200 else 1)"

CMD ["python", "/app/app.py"]

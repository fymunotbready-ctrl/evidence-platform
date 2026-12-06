FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends poppler-utils \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . .

ENV PYTHONUNBUFFERED=1 \
    PORT=10000 \
    EP_DATA=/data/server \
    EVIDENCE_HOME=/data/engine \
    EP_MEMORY_DIR=/data/memory

EXPOSE 10000
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','10000'), timeout=3).read()"

CMD ["python3", "-m", "server.app"]

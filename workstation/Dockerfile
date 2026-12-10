# Máquina de desenvolvimento dos bots: git, Node, Python e os agentes de código.
FROM node:22-bookworm-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WORK_DIR=/work
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates python3 python3-pip python3-venv \
        build-essential ripgrep curl util-linux procps \
    && rm -rf /var/lib/apt/lists/*
RUN npm install -g @anthropic-ai/claude-code @openai/codex @qwen-code/qwen-code && npm cache clean --force
WORKDIR /code
COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt
COPY zz-askpass /usr/local/bin/zz-askpass
COPY service.py .
RUN chmod 755 /usr/local/bin/zz-askpass && mkdir -p /work
# O gerenciador roda como root só para trocar de usuário: cada bot executa com um uid próprio.
CMD ["uvicorn", "service:app", "--host", "0.0.0.0", "--port", "9100", "--timeout-graceful-shutdown", "10"]

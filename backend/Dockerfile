FROM python:3.12-slim AS wasi
COPY install_python_wasi.py /tmp/install_python_wasi.py
RUN python /tmp/install_python_wasi.py /python-wasi --runtime-only \
    && chmod -R a+rX /python-wasi

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /code
# Fontes DejaVu: os PDFs que os bots geram saem com acentos e símbolos.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home dot && install -d -m 0700 -o dot -g dot /var/lib/dot-secrets
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

FROM base AS test
COPY requirements-dev.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY evals ./evals
COPY tests ./tests
USER dot
CMD ["pytest", "-p", "no:cacheprovider"]

FROM base AS runtime
COPY --from=wasi /python-wasi /opt/python-wasi
COPY install_python_wasi.py /tmp/install_python_wasi.py
RUN python /tmp/install_python_wasi.py /opt/python-wasi --packages-only \
    && rm /tmp/install_python_wasi.py
ENV PYTHON_SANDBOX_RUNTIME=/opt/python-wasi
USER dot
# Cada aba aberta mantém /api/events conectado: sem limite, a API só parava morta pelo Docker.
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "5"]

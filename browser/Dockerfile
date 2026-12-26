FROM python:3.12-slim AS egress
WORKDIR /code
COPY egress.py .
USER 65534
CMD ["python", "/code/egress.py"]

# Só o Chromium "headless shell" (o mesmo que o modo headless já usava), sem Firefox, WebKit
# nem o Chrome completo da imagem oficial do Playwright: imagem bem menor e menos memória.
FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PROFILE_DIR=/profiles \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /code
COPY requirements.txt .
# O Node que vem com o Playwright precisa da libatomic, que a imagem slim não traz.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 fonts-noto-color-emoji \
    && pip install --no-cache-dir -r requirements.txt \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* /root/.cache \
    && groupadd --gid 1001 pwuser && useradd --create-home --uid 1001 --gid 1001 pwuser \
    && mkdir -p /profiles && chown pwuser:pwuser /profiles
COPY service.py egress.py supervisor.py engine_browser_use.py site_login.py targets.py whatsapp.py .
USER pwuser
# Ao parar, fecha os navegadores com calma para gravar cookies e logins no volume.
CMD ["uvicorn", "service:app", "--host", "0.0.0.0", "--port", "9000", "--timeout-graceful-shutdown", "10"]

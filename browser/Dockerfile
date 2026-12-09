FROM python:3.12-slim AS egress
WORKDIR /code
COPY egress.py .
USER 65534
CMD ["python", "/code/egress.py"]

FROM mcr.microsoft.com/playwright/python:v1.52.0-noble AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PROFILE_DIR=/profiles
WORKDIR /code
COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt \
    && mkdir -p /profiles && chown pwuser:pwuser /profiles
COPY service.py egress.py .
USER pwuser
# Ao parar, fecha os navegadores com calma para gravar cookies e logins no volume.
CMD ["uvicorn", "service:app", "--host", "0.0.0.0", "--port", "9000", "--timeout-graceful-shutdown", "10"]

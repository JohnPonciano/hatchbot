FROM mcr.microsoft.com/playwright/python:v1.52.0-noble
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PROFILE_DIR=/profiles
WORKDIR /code
COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt \
    && mkdir -p /profiles && chown pwuser:pwuser /profiles
COPY service.py .
USER pwuser
CMD ["uvicorn", "service:app", "--host", "0.0.0.0", "--port", "9000"]

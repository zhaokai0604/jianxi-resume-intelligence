FROM python:3.10-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libglib2.0-0 libgl1 fonts-noto-cjk gosu \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY backend /app/backend
COPY assets /app/assets

COPY backend/container-entrypoint.sh /usr/local/bin/container-entrypoint
RUN useradd --system --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chmod 755 /usr/local/bin/container-entrypoint

WORKDIR /app/backend

ENTRYPOINT ["/usr/local/bin/container-entrypoint"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

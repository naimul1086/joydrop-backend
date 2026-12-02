FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860

COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /app/storage/temp && \
    chmod -R 777 /app

EXPOSE 7860

CMD ["sh", "-c", "flask --app run.py db upgrade && exec gunicorn -w 1 --threads 8 -b 0.0.0.0:${PORT:-7860} --timeout 0 run:app"]

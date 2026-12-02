# JoyDrop Flask Backend

Independent Python 3.11+ Flask REST API for media inspection, FFmpeg conversion, ID3 artwork embedding, background job execution (Redis + Celery in production, bounded local runner in development), and session-isolated history persistence.

## Setup & Database Migrations

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
flask --app run.py db upgrade
```

## Running Locally vs. Production

- **Local Development (`USE_CELERY=false`)**:
  ```bash
  python run.py
  ```
- **Production (`USE_CELERY=true` with Redis)**:
  ```bash
  celery -A celery_worker.celery_app worker --loglevel=info --concurrency=4
  gunicorn -w 4 -b 0.0.0.0:5000 --timeout 120 run:app
  ```

## Running Automated Tests

```bash
pytest -v
```

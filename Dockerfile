FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PATH=/app/.venv/bin:$PATH

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src

# Utente senza privilegi: può scrivere solo in /app/data (archivio locale) e in /tmp.
RUN useradd --uid 1000 app && mkdir data && chown app data
USER app

CMD ["uvicorn", "etl.api:app", "--host", "0.0.0.0", "--port", "8000"]

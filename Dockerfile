# Le dipendenze si installano in uno stadio a parte: git e il token per il repo privato
# bynca-collettore (ADR 0007) non arrivano nell'immagine finale.
FROM python:3.13-slim AS dipendenze

RUN apt-get update && apt-get install -y --no-install-recommends git \
    && apt-get clean && pip install --no-cache-dir uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
# Il token è un secret di build (docker build --secret id=github_token,env=...): non resta in
# nessun layer né in un file di configurazione, git lo legge solo dalle variabili di questo comando.
RUN --mount=type=secret,id=github_token \
    GIT_CONFIG_COUNT=1 \
    GIT_CONFIG_KEY_0="url.https://x-access-token:$(cat /run/secrets/github_token)@github.com/Bynca/bynca-collettore.insteadOf" \
    GIT_CONFIG_VALUE_0="https://github.com/Bynca/bynca-collettore" \
    uv sync --frozen --no-dev --no-install-project

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PATH=/app/.venv/bin:$PATH

WORKDIR /app

COPY --from=dipendenze /app/.venv ./.venv
COPY src ./src

# Utente senza privilegi: può scrivere solo in /app/data (archivio locale) e in /tmp.
RUN useradd --uid 1000 app && mkdir data && chown app data
USER app

CMD ["uvicorn", "etl.api:app", "--host", "0.0.0.0", "--port", "8000"]

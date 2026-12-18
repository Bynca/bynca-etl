# Le dipendenze si installano in uno stadio a parte: git e l'accesso al repo privato
# bynca-collettore (ADR 0007, ADR 0009) non arrivano nell'immagine finale.
FROM python:3.13-slim AS dipendenze

RUN apt-get update && apt-get install -y --no-install-recommends git openssh-client \
    && apt-get clean && pip install --no-cache-dir uv

# chiave host di github.com, da https://api.github.com/meta
RUN mkdir -p -m 0700 /root/.ssh && echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" > /root/.ssh/known_hosts

WORKDIR /app
COPY pyproject.toml uv.lock ./
# La deploy key arriva dall'agente ssh di chi costruisce (docker build --ssh default): non resta in
# nessun layer né in un file. git passa da https a ssh solo per il collettore e solo in questo comando.
RUN --mount=type=ssh \
    GIT_CONFIG_COUNT=1 \
    GIT_CONFIG_KEY_0="url.ssh://git@github.com/Bynca/bynca-collettore.insteadOf" \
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

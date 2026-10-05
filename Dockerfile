FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system medilink \
    && useradd --system --gid medilink --home-dir /app medilink

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY . .
RUN chmod +x /app/scripts/docker-entrypoint.sh \
    && chown -R medilink:medilink /app

USER medilink
EXPOSE 8000

ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]

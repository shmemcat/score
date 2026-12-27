FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
COPY score_server ./score_server
RUN uv sync --locked --no-dev
ARG VERSION=development
ARG REVISION=unknown
ENV PATH="/app/.venv/bin:$PATH" SCORE_SERVER_VERSION=$VERSION SCORE_SOURCE_REVISION=$REVISION SCORE_AUTO_CREATE_SCHEMA=0 SCORE_REQUIRE_ACCOUNTS=1
RUN useradd --create-home score && mkdir -p /app/.local && chown -R score:score /app
USER score
EXPOSE 5106
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5106/ready', timeout=2)"
CMD ["gunicorn", "--bind", "0.0.0.0:5106", "--workers", "1", "--threads", "128", "--worker-class", "gthread", "score_server.wsgi:app"]

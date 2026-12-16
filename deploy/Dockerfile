FROM ghcr.io/astral-sh/uv:0.13.8 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --extra server --no-dev --no-install-project --no-cache
COPY src/ src/
USER 10001:10001
EXPOSE 8123
CMD ["/app/.venv/bin/uvicorn", "sway_game.server.application:create_app", "--factory", "--workers", "1", "--host", "0.0.0.0", "--port", "8123", "--ws", "websockets-sansio", "--ws-max-size", "8192", "--no-access-log"]

FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir .

RUN useradd --create-home --uid 10001 mcp
USER mcp

# Idle so Hermes can `docker exec -i` a fresh stdio MCP process per connection.
CMD ["sleep", "infinity"]

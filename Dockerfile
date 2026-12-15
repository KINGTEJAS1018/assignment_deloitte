FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ASSISTANT_DATA_DIR=/app/data

WORKDIR /app

# Create a non-root user and persistent data mount point
RUN useradd --create-home --shell /bin/bash assistant \
    && mkdir -p /app/data \
    && chown -R assistant:assistant /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts

RUN pip install --no-cache-dir -e .

USER assistant
VOLUME ["/app/data"]

# Default command prints resolved M1 storage paths; overridden in M3 when API server is added
CMD ["python", "-m", "assistant.cli", "paths"]

# Dockerfile using UV
FROM python:3.11-slim

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Install system dependencies for OpenCV
RUN apt-get update && apt-get install -y \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender-dev \
    libgomp1 \
    libgtk-3-0 \
    libavcodec-dev \
    libavformat-dev \
    libswscale-dev \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy project files
COPY pyproject.toml uv.lock ./

# Sync dependencies
RUN uv sync --frozen

# Copy application code
COPY cat_wheel_service.py .
COPY .env* ./

# Create logs directory
RUN mkdir -p /app/logs /app/data

# Create non-root user
RUN useradd -m -u 1000 catwheel && \
    chown -R catwheel:catwheel /app
USER catwheel

# Health check - test ESP32 connection
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD uv run python -c "import requests; import os; requests.get(f'http://{os.getenv(\"ESP32_IP\", \"192.168.20.58\")}/capture', timeout=5)" || exit 1

# Run the service
CMD ["uv", "run", "python", "cat_wheel_service.py"]
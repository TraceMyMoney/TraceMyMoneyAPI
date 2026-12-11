FROM python:3.11-slim
WORKDIR /app

# Install dependencies
COPY pyproject.toml .
COPY uv.lock .

RUN pip install uv
ENV UV_SYSTEM_PYTHON=1
RUN uv sync --no-cache

# Copy application
COPY ./app ./app

# Database migrations: the deploy runs `alembic upgrade head` in this image.
COPY alembic.ini alembic.ini
COPY ./alembic ./alembic

# Expose port
EXPOSE 8000

# Run the application
CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

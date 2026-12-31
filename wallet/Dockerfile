FROM python:3.12-slim
RUN pip install --no-cache-dir uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-cache
COPY manage.py ./
COPY config config
COPY accounts accounts
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER nobody
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "8"]

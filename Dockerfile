FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN uv sync --frozen --no-dev

# This host's virtual CPU lacks x86-64-v2; numpy 2.3.x is the last line that runs on it.
RUN uv pip install --python /app/.venv/bin/python --reinstall --no-deps "numpy>=2.3.2,<2.4"
RUN /app/.venv/bin/python -c "import numpy, shapely; print('numpy ok', numpy.__version__)"

ENV PATH="/app/.venv/bin:$PATH"
RUN useradd -m app && chown -R app:app /app
USER app
EXPOSE 8000
CMD ["uvicorn", "jod562_gis_backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]

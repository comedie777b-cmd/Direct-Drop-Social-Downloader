FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY server.py index.html ./
RUN useradd --system --uid 10001 --home-dir /nonexistent --no-create-home appuser
USER appuser
CMD ["python", "server.py"]

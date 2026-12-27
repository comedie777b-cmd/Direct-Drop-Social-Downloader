FROM python:3.12-slim

# Install Node.js and ffmpeg (required by yt-dlp for merging streams)
RUN apt-get update && apt-get install -y --no-install-recommends \
        nodejs \
        npm \
        ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && node --version && python -c "import yt_dlp, yt_dlp.version; print('yt-dlp', yt_dlp.version.__version__)"

COPY server.py index.html ./

# Container networking requires an explicit non-loopback bind.
ENV HOST=0.0.0.0 PORT=8000

EXPOSE 8000

CMD ["python", "server.py"]

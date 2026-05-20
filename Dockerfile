FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    mpv \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir requests yt-dlp

COPY daemon.py .
COPY scripts/bgm.sh scripts/bgm.sh

ENV VOICEVOX_URL=http://192.168.40.116:50021
ENV VOICEVOX_SPEAKER=3

CMD ["python3", "daemon.py", "start"]

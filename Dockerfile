FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m piper.download_voices ru_RU-irina-medium --download-dir /opt/voices
COPY . .
ENV VOICES_DIR=/opt/voices PYTHONUNBUFFERED=1
CMD ["python", "main.py"]

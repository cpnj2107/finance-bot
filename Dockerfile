FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Jakarta \
    PADDLE_PDX_CACHE_HOME=/app/data/paddleocr HF_HOME=/app/data/paddleocr/hf \
    PADDLE_PDX_EAGER_INIT=False PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True

# libgl1 & glib: dibutuhkan OpenCV milik PaddleOCR
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-ocr.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-ocr.txt pytest
COPY . .

VOLUME ["/app/data"]
CMD ["python", "-m", "bot.main"]

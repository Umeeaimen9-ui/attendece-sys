FROM python:3.11-slim

WORKDIR /app

# System packages required by OpenCV & curl
RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 libgl1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Create runtime directories & pre-download YuNet / SFace models if not present
RUN mkdir -p database static/faces face_module/models backups && \
    if [ ! -f face_module/models/face_detection_yunet_2023mar.onnx ]; then \
      curl -fSL -o face_module/models/face_detection_yunet_2023mar.onnx \
      https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx; \
    fi && \
    if [ ! -f face_module/models/face_recognition_sface_2021dec.onnx ]; then \
      curl -fSL -o face_module/models/face_recognition_sface_2021dec.onnx \
      https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx; \
    fi && \
    chmod -R 777 database static face_module/models backups

EXPOSE 5000

# Auto-seed initial admin if DB has none, then start Gunicorn
CMD python -c 'import os; from database.db import init_db, query; from authentication.auth_service import create_user; init_db(); not query("SELECT 1 FROM users WHERE role = ? LIMIT 1", ("admin",)) and create_user(os.environ.get("DEFAULT_ADMIN_USER", "admin"), os.environ.get("DEFAULT_ADMIN_PASS", "Admin@12345"), "System Admin", "admin", None)' && gunicorn main:app --bind 0.0.0.0:${PORT:-5000} --workers 1 --threads 4 --timeout 120
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends fonts-nanum && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "PyMySQL==1.1.*" cryptography "matplotlib==3.10.*"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

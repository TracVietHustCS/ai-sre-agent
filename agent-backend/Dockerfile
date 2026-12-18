FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts

EXPOSE 8000

# network_mode: host trong compose → chỉ nghe trên 127.0.0.1, không mở ra mạng ngoài
CMD ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"]

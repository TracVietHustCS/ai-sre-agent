FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV STREAMLIT_SERVER_PORT=3000 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_HEADLESS=true \
    DASHBOARD_MOCK=0 \
    AGENT_BACKEND_URL=http://agent-backend:8000

EXPOSE 3000

CMD ["streamlit", "run", "app.py", "--server.port=3000", "--server.address=0.0.0.0"]

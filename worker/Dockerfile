FROM python:3.12-slim
WORKDIR /app
RUN python -m pip install --no-cache-dir --upgrade pip==26.2
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY worker worker
USER 10001
CMD ["python","worker/worker.py"]

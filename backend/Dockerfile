FROM python:3.12-slim
WORKDIR /app
RUN python -m pip install --no-cache-dir --upgrade pip==26.2
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
USER 10001
CMD ["uvicorn","main:app","--no-access-log","--host","0.0.0.0","--port","8000"]

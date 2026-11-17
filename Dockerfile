FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV SPOOLSYNC_HOST=0.0.0.0
VOLUME /app/data
EXPOSE 8000
CMD ["sh", "-c", "python -m uvicorn spoolsync.app:app --host $SPOOLSYNC_HOST --port 8000"]

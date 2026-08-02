FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY collect/ collect/
COPY web/ web/

# Volume pour la base de données et les caches
VOLUME /app/data

EXPOSE 5001

# Web server : Gunicorn 4 workers
CMD ["gunicorn", "--bind", "0.0.0.0:5001", "--workers", "4", "--timeout", "60", "--chdir", "/app/web", "app:app"]

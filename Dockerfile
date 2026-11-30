FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 club && useradd --uid 10001 --gid club --no-create-home club \
    && install -d -o club -g club -m 0700 /data /backups
COPY manage.py .
COPY config/ config/
COPY club/ club/
COPY projects/ projects/
COPY static/ static/
COPY templates/ templates/
RUN DJANGO_ENV=development DJANGO_SECRET_KEY=static-build-only python manage.py collectstatic --noinput
ENV DJANGO_ENV=production DJANGO_DB_PATH=/data/db.sqlite3
USER club
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "2", "--error-logfile", "-"]

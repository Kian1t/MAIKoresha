FROM postgres:18-trixie
ENTRYPOINT []
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV PATH="/opt/venv/bin:${PATH}"
WORKDIR /app
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv \
    && rm -rf /var/lib/apt/lists/* && python3 -m venv /opt/venv \
    && pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 club && useradd --uid 10001 --gid club --no-create-home club \
    && install -d -o club -g club -m 0700 /data /backups
COPY manage.py .
COPY config/ config/
COPY ops/release.sh ops/
COPY club/ club/
COPY projects/ projects/
COPY static/ static/
COPY templates/ templates/
RUN DJANGO_ENV=development DJANGO_SECRET_KEY=static-build-only python manage.py collectstatic --noinput
RUN DJANGO_ENV=development DJANGO_SECRET_KEY=static-build-only python manage.py shell -c \
    "from django.contrib.auth.hashers import make_password, check_password; h = make_password('container self-test'); assert h.startswith('argon2\$argon2id\$') and check_password('container self-test', h)"
ENV DJANGO_ENV=production DJANGO_DB_PATH=/data/db.sqlite3
USER club
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "2", "--error-logfile", "-"]

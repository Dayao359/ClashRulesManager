FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.v2_site CRM_DATA_DIR=/data
WORKDIR /app
COPY backend/requirements.txt backend/container.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: -r container.txt && python -m pip check
COPY backend/ ./
COPY LICENSE THIRD_PARTY_NOTICES.md ./
COPY licenses/ ./licenses/
COPY deploy/v2/health.py deploy/start.sh ./
RUN CRM_DATA_DIR=/tmp CRM_PUBLIC_URL=https://build.invalid \
    CRM_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')" \
    python manage.py collectstatic --noinput --verbosity 0 \
    && test -s staticfiles/dispatch/board.css && test -s staticfiles/routing/manager.css && test -s staticfiles/admin/css/base.css \
    && chmod -R a+rX /app
USER 10001:10001
EXPOSE 8765
CMD ["sh", "/app/start.sh"]

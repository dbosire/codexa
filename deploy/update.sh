#!/usr/bin/env bash
# Pull the latest code and redeploy:   cd /var/www/codexa && sudo bash deploy/update.sh
set -euo pipefail
APP=/var/www/codexa
cd "$APP"
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }

git pull --ff-only
.venv/bin/pip install -q -r requirements-prod.txt
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py i18n_sync --compile
chown -R www-data:www-data media protected var
cp deploy/systemd/codexa-*.service /etc/systemd/system/
systemctl daemon-reload
systemctl restart codexa-web codexa-worker codexa-beat

HOST="$(grep -E '^SITE_URL=' .env | sed -E 's|^SITE_URL=https?://||; s|/.*||')"
sleep 2
curl -sS -o /dev/null -w "Deployed. App health: %{http_code}\n" -L -H "Host: ${HOST}" -H "X-Forwarded-Proto: https" http://127.0.0.1:8001/health/

#!/usr/bin/env bash
# Pull the latest code and redeploy:   cd /var/www/codexa && sudo bash deploy/update.sh
set -euo pipefail
{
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
bash deploy/apache_sync.sh "$HOST"

sleep 2
curl -sS -o /dev/null -w "App health: %{http_code}\n" --unix-socket /run/codexa/gunicorn.sock -H "Host: ${HOST}" -H "X-Forwarded-Proto: https" http://localhost/health/
curl -sS -o /dev/null -w "Public site: %{http_code}\n" "https://${HOST}/health/" || true
exit 0
}

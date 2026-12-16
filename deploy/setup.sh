#!/usr/bin/env bash
# One-time server setup for Codexa on Ubuntu 24.04+ / Debian 12+ (MySQL + Apache + Gunicorn + Redis + Celery).
#
#   sudo git clone <your-repo-url> /var/www/codexa
#   cd /var/www/codexa
#   sudo bash deploy/setup.sh your-domain.com you@your-domain.com
#
# Safe to re-run: it keeps an existing .env and database password.
set -euo pipefail

DOMAIN="${1:?usage: sudo bash deploy/setup.sh your-domain.com [email-for-letsencrypt]}"
EMAIL="${2:-}"
APP=/var/www/codexa

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo."; exit 1; }
[ "$(pwd)" = "$APP" ] || { echo "Run this from $APP (clone the repo there first)."; exit 1; }

echo "==> Installing system packages"
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    git curl openssl python3 python3-venv python3-dev build-essential pkg-config \
    default-libmysqlclient-dev default-mysql-server redis-server \
    apache2 libapache2-mod-xsendfile certbot python3-certbot-apache

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || {
    echo "Codexa needs Python 3.12+ (Django 6). Use Ubuntu 24.04+ / Debian 13+, or install python3.12 and edit this script."; exit 1; }

echo "==> Database and .env"
if [ ! -f .env ]; then
    DB_PASSWORD="$(openssl rand -hex 24)"
    SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')"
    mysql -e "CREATE DATABASE IF NOT EXISTS codexa CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
              CREATE USER IF NOT EXISTS 'codexa'@'localhost' IDENTIFIED BY '${DB_PASSWORD}';
              ALTER USER 'codexa'@'localhost' IDENTIFIED BY '${DB_PASSWORD}';
              GRANT ALL PRIVILEGES ON codexa.* TO 'codexa'@'localhost';
              FLUSH PRIVILEGES;"
    sed -e "s|__DOMAIN__|${DOMAIN}|g" -e "s|__SECRET_KEY__|${SECRET}|g" -e "s|__DB_PASSWORD__|${DB_PASSWORD}|g" \
        deploy/env.production.example > .env
    echo "    Created .env (database password and secret key generated). Add payment/email/AI keys there later."
else
    echo "    Keeping existing .env"
fi
chown root:www-data .env
chmod 640 .env

echo "==> Python environment"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip wheel
.venv/bin/pip install -r requirements-prod.txt

echo "==> Folders and permissions"
mkdir -p media protected var staticfiles
chown -R www-data:www-data media protected var

echo "==> Django: migrate, static files, translations, reference data"
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py i18n_sync --compile
.venv/bin/python manage.py seed_demo --no-demo
.venv/bin/python manage.py shell -c "from django.contrib.sites.models import Site; Site.objects.update_or_create(pk=1, defaults={'domain': '${DOMAIN}', 'name': 'Codexa'})"
chown -R www-data:www-data media protected var

echo "==> Background services"
cp deploy/systemd/codexa-*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now redis-server codexa-web codexa-worker codexa-beat

echo "==> Apache"
a2enmod proxy proxy_http headers expires xsendfile ssl rewrite >/dev/null
sed "s|__DOMAIN__|${DOMAIN}|g" deploy/apache/codexa.conf > /etc/apache2/sites-available/codexa.conf
a2ensite codexa >/dev/null
a2dissite 000-default >/dev/null 2>&1 || true
apache2ctl configtest
systemctl reload apache2

echo "==> HTTPS certificate (Let's Encrypt)"
if [ -n "$EMAIL" ]; then CB_MAIL=(-m "$EMAIL"); else CB_MAIL=(--register-unsafely-without-email); fi
if certbot --apache --redirect --non-interactive --agree-tos "${CB_MAIL[@]}" -d "$DOMAIN" -d "www.$DOMAIN" \
   || certbot --apache --redirect --non-interactive --agree-tos "${CB_MAIL[@]}" -d "$DOMAIN"; then
    sed -i 's/^SECURE_SSL_REDIRECT=.*/SECURE_SSL_REDIRECT=True/' .env
    echo "    HTTPS is on."
else
    sed -i 's/^SECURE_SSL_REDIRECT=.*/SECURE_SSL_REDIRECT=False/' .env
    echo "    !! Certificate failed (is the domain's DNS A record pointing at this server?)."
    echo "    !! Serving over HTTP for now. Fix DNS, then run: sudo certbot --apache --redirect -d $DOMAIN"
    echo "    !! and set SECURE_SSL_REDIRECT=True in .env, then: sudo systemctl restart codexa-web"
fi
systemctl restart codexa-web codexa-worker codexa-beat

echo "==> Checks"
.venv/bin/python manage.py check --deploy || true
sleep 2
curl -sS -o /dev/null -w "    app health: %{http_code}\n" -L -H "Host: ${DOMAIN}" -H "X-Forwarded-Proto: https" http://127.0.0.1:8001/health/ || true

cat <<EOF

Done. Next:
  1. Create your admin account:   cd $APP && sudo .venv/bin/python manage.py createsuperuser
  2. Add payment, email and AI keys to $APP/.env, then: sudo systemctl restart codexa-web codexa-worker
  3. Future updates:              cd $APP && sudo bash deploy/update.sh
EOF

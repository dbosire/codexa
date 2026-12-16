#!/usr/bin/env bash
# Install or refresh Codexa's Apache site. Called by setup.sh and update.sh:  sudo bash deploy/apache_sync.sh <domain>
# Keeps certbot's edits: an existing site file is patched, not overwritten.
set -euo pipefail
DOMAIN="${1:?domain required}"
SITES=/etc/apache2/sites-available
SOCK='unix:/run/codexa/gunicorn.sock|http://localhost/'

a2enmod proxy proxy_http headers expires xsendfile ssl rewrite >/dev/null
if [ ! -f "$SITES/codexa.conf" ]; then
    sed "s|__DOMAIN__|${DOMAIN}|g" deploy/apache/codexa.conf > "$SITES/codexa.conf"
fi
# Older installs proxied to 127.0.0.1:8001, which can clash with other apps on the server.
for f in "$SITES/codexa.conf" "$SITES/codexa-le-ssl.conf"; do
    [ -f "$f" ] || continue
    sed -i -E \
        -e "s#^([[:space:]]*)ProxyPass / http://127\.0\.0\.1:8001/#\1ProxyPass / ${SOCK}#" \
        -e "s#^([[:space:]]*)ProxyPassReverse / http://127\.0\.0\.1:8001/#\1ProxyPassReverse / http://localhost/#" \
        -e 's#^([[:space:]]*)RequestHeader set X-Forwarded-Proto "http"$#\1RequestHeader set X-Forwarded-Proto "expr=%{REQUEST_SCHEME}"#' \
        -e '/RequestHeader set X-Forwarded-Proto "https" env=HTTPS/d' \
        "$f"
    if ! grep -q "X-Real-IP" "$f"; then
        sed -i -E 's#^([[:space:]]*)(RequestHeader set X-Forwarded-Proto "expr=%\{REQUEST_SCHEME\}")$#\1\2\n\1RequestHeader set X-Real-IP "expr=%{REMOTE_ADDR}"#' "$f"
    fi
done
a2ensite codexa >/dev/null
apache2ctl configtest
systemctl reload apache2

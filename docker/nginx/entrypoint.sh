#!/bin/sh
set -eu

DJANGO_ADMIN_URL="$(printf '%s' "${DJANGO_ADMIN_URL:-admin}" | sed 's:^/*::; s:/*$::')"
if [ -z "$DJANGO_ADMIN_URL" ]; then
    DJANGO_ADMIN_URL="admin"
fi
export DJANGO_ADMIN_URL

rm -f /etc/nginx/conf.d/default.conf
envsubst '$NGINX_HOST $DJANGO_ADMIN_URL' < /etc/nginx/app.conf.template > /etc/nginx/conf.d/app.conf

(while :; do sleep 6h & wait "$!"; nginx -s reload; done) &
exec nginx -g 'daemon off;'

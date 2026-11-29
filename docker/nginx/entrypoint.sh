#!/bin/sh
set -eu

export ADMINER_PATH="${ADMINER_PATH:-db-admin}"
rm -f /etc/nginx/conf.d/default.conf
envsubst '$NGINX_HOST $ADMINER_PATH' < /etc/nginx/app.conf.template > /etc/nginx/conf.d/app.conf
htpasswd -nb "$ADMINER_USER" "$ADMINER_PASSWORD" > /etc/nginx/.adminer.htpasswd

(while :; do sleep 6h & wait "$!"; nginx -s reload; done) &
exec nginx -g 'daemon off;'

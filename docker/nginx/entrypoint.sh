#!/bin/sh
set -eu

rm -f /etc/nginx/conf.d/default.conf
envsubst '$NGINX_HOST' < /etc/nginx/app.conf.template > /etc/nginx/conf.d/app.conf

(while :; do sleep 6h & wait "$!"; nginx -s reload; done) &
exec nginx -g 'daemon off;'

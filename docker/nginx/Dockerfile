FROM nginx:1.31.11-alpine

RUN apk update && apk add --no-cache apache2-utils && rm -f /etc/nginx/conf.d/default.conf

COPY app.conf.template /etc/nginx/app.conf.template
COPY entrypoint.sh /usr/local/bin/nginx-entrypoint.sh
RUN chmod +x /usr/local/bin/nginx-entrypoint.sh

ENTRYPOINT ["/usr/local/bin/nginx-entrypoint.sh"]

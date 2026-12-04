FROM node:26-alpine AS builder

WORKDIR /app

COPY app/.npmrc app/package.json app/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY app/ ./

ARG EXPO_PUBLIC_API_URL=https://api.highgate-ladder.co.uk
ENV EXPO_PUBLIC_API_URL=${EXPO_PUBLIC_API_URL}

RUN npm run build:web

FROM nginx:1.31.10-alpine

RUN rm -f /etc/nginx/conf.d/default.conf
COPY docker/expo-web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 80

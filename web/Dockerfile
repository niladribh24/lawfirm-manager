# For later use (development runs with `make web`; Docker is not required).
# Build context is the repo root (see docker-compose.yml) because the Help page imports docs/USER_GUIDE.md.
# Stage 1: build the static bundle.  Stage 2: nginx serves it and proxies /api to the api service.
FROM node:20-alpine AS build
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
COPY docs/USER_GUIDE.md /app/docs/USER_GUIDE.md
RUN npm run build

FROM nginx:1.27-alpine
COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/web/dist /usr/share/nginx/html
EXPOSE 80

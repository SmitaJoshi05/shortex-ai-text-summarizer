FROM caddy:2-alpine
USER root
# Keep the upstream Caddy entrypoint, refreshing its Alpine OS packages.
RUN apk upgrade --no-cache

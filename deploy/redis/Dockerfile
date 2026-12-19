FROM redis:8-alpine
USER root
# The upstream image can lag Alpine's security repository. Apply current
# OS package fixes at build time; Compose still runs Redis as user redis.
RUN apk upgrade --no-cache
USER redis

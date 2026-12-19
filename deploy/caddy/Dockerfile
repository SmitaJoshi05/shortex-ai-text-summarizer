# Rebuild stock Caddy modules using patched Go compiler and the two libraries
# whose fixable advisory versions were reported by the container scan.
FROM golang:1.27.5-alpine AS builder
WORKDIR /src
ENV GOTOOLCHAIN=local CGO_ENABLED=0
COPY main.go go.mod ./
RUN go mod tidy \
    && go build -trimpath -ldflags="-s -w" -o /out/caddy .

FROM caddy:2-alpine
USER root
RUN apk upgrade --no-cache
COPY --from=builder /out/caddy /usr/bin/caddy

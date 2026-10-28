# Multi-stage Dockerfile for jod-router: Proprietary Go Routing Microservice
FROM golang:alpine AS builder

WORKDIR /app
COPY go.mod go.sum ./
RUN go mod download

COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-w -s" -o /app/jod-router-serve ./cmd/server
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-w -s" -o /app/jod-router-build ./cmd/builder

# Runtime Stage: Ultra-lean container (~20 MB total)
FROM alpine:3.20

RUN apk add --no-cache ca-certificates tzdata curl

WORKDIR /app
COPY --from=builder /app/jod-router-serve /app/jod-router-serve
COPY --from=builder /app/jod-router-build /app/jod-router-build

EXPOSE 5000

ENV PORT=5000 \
    DATABASE_URL=postgresql://postgres:postgres@192.168.0.127:5432/jod562_gis \
    TABLE_NAME=road_networks_gj \
    REDIS_URL=redis://192.168.0.127:6379/0 \
    GRAPH_BIN_PATH=/app/data/network.graph.bin

HEALTHCHECK --interval=15s --timeout=5s --retries=5 --start-period=10s \
  CMD curl -f http://localhost:5000/health || exit 1

ENTRYPOINT ["/app/jod-router-serve"]

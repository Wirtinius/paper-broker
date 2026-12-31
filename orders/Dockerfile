FROM golang:1.26-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY *.go schema.sql ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /orders .

FROM alpine:3
COPY --from=build /orders /usr/local/bin/orders
USER nobody
CMD ["orders"]

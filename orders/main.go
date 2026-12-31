// Orders leads every purchase through its steps: hold the money, issue the shares, charge the money.
package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"

	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	if err := run(ctx); err != nil {
		slog.Error("cannot run", "error", err)
		os.Exit(1)
	}
}

func run(ctx context.Context) error {
	store, err := openStore(ctx, setting("DATABASE_URL", "postgresql://orders:orders@localhost:5436/orders"))
	if err != nil {
		return err
	}
	defer store.db.Close()

	connection, err := nats.Connect(setting("NATS_URL", "nats://localhost:4225"),
		nats.Name("orders"), nats.RetryOnFailedConnect(true), nats.MaxReconnects(-1), nats.ReconnectWait(500*time.Millisecond))
	if err != nil {
		return err
	}
	defer connection.Close()
	js, err := jetstream.New(connection)
	if err != nil {
		return err
	}

	var work sync.WaitGroup
	work.Go(func() { forever(ctx, "consume", store, js, consume) })
	work.Go(func() { forever(ctx, "relay", store, js, relay) })

	server := &http.Server{
		Addr: setting("ADDRESS", ":8000"), Handler: api{store}.handler(), ReadHeaderTimeout: 5 * time.Second,
	}
	go func() {
		<-ctx.Done()
		last, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = server.Shutdown(last)
	}()
	slog.Info("listening", "address", server.Addr)
	if err := server.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	work.Wait() // finish what is in progress
	return nil
}

func setting(name, otherwise string) string {
	if value := os.Getenv(name); value != "" {
		return value
	}
	return otherwise
}

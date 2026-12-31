package main

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"strings"
	"time"

	"github.com/nats-io/nats.go/jetstream"
)

const (
	streamName = "BROKER"
	knockAgain = time.Second // when the queue comes again with a message that nobody took
	pause      = 50 * time.Millisecond
)

// Which step of the purchase an answer of the wallet starts. The page breaks the service by these names.
var steps = map[string]string{
	"MoneyHeld":     "issue",
	"HoldRefused":   "finish",
	"MoneyCharged":  "finish",
	"MoneyReleased": "finish",
}

var errUnreadable = errors.New("unreadable message")

// do handles one event of the wallet. It returns false if the queue must keep the message and come again.
func do(ctx context.Context, store *Store, subject string, body []byte) (bool, error) {
	answer := subject[strings.LastIndex(subject, ".")+1:]
	step, known := steps[answer]
	if !known {
		return true, nil // a deposit, for example: not about any order
	}
	var event struct {
		Account string
		Data    Data
	}
	if json.Unmarshal(body, &event) != nil || !isUUID(event.Account) || event.Data.Order == "" {
		return false, errUnreadable
	}
	account, order := event.Account, event.Data.Order

	if broken, err := store.knock(ctx, account); broken || err != nil {
		return false, err
	}
	if broken, err := reach(ctx, store.db, account, step, "before"); broken || err != nil {
		return false, err
	}
	moved, err := store.change(ctx, account, step, func(book *Book) (Event, Command, bool) {
		return book.react(answer, order, event.Data.Reason)
	})
	if err != nil {
		return false, err
	}
	slog.Info(answer, "order", order, "moved", moved)
	fault, err := store.fault(ctx, account)
	return fault == nil || !fault.Broken, err
}

// consume listens to the wallet until the context ends.
func consume(ctx context.Context, store *Store, js jetstream.JetStream) error {
	queue, err := js.CreateOrUpdateConsumer(ctx, streamName, jetstream.ConsumerConfig{
		Durable: "orders", FilterSubject: "events.wallet.>",
		AckPolicy: jetstream.AckExplicitPolicy, AckWait: 5 * time.Second, MaxAckPending: 10_000,
	})
	if err != nil {
		return err
	}
	messages, err := queue.Messages()
	if err != nil {
		return err
	}
	defer messages.Stop()
	go func() {
		<-ctx.Done()
		messages.Stop()
	}()
	for {
		message, err := messages.Next()
		if err != nil {
			return err
		}
		done, err := do(ctx, store, message.Subject(), message.Data())
		switch {
		case errors.Is(err, errUnreadable):
			slog.Error("unreadable message", "subject", message.Subject(), "body", string(message.Data()))
			err = message.Term()
		case done:
			err = message.Ack()
		default:
			if err != nil {
				slog.Error("could not handle a message", "subject", message.Subject(), "error", err)
			}
			err = message.NakWithDelay(knockAgain)
		}
		if err != nil {
			return err
		}
	}
}

// relay publishes the outbox: send, wait until the queue has stored the message, then delete the row. In that order.
// A crash in between sends the message again. Everybody who listens can take a repeat, a loss they cannot.
func relay(ctx context.Context, store *Store, js jetstream.JetStream) error {
	for {
		messages, err := store.waiting(ctx)
		if err != nil {
			return err
		}
		for _, message := range messages {
			if _, err := js.Publish(ctx, message.Subject, message.Body, jetstream.WithMsgID(message.Key)); err != nil {
				return err
			}
		}
		if len(messages) > 0 {
			if err := store.forget(ctx, messages); err != nil {
				return err
			}
			continue
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(pause):
		}
	}
}

// openStream finds the stream, or creates it if this service is the first one to start.
func openStream(ctx context.Context, js jetstream.JetStream) error {
	_, err := js.Stream(ctx, streamName)
	if !errors.Is(err, jetstream.ErrStreamNotFound) {
		return err
	}
	_, err = js.CreateStream(ctx, jetstream.StreamConfig{
		Name: streamName, Subjects: []string{"commands.>", "events.>"},
	})
	if errors.Is(err, jetstream.ErrStreamNameAlreadyInUse) { // another service was faster
		return nil
	}
	return err
}

// forever starts the work again after every failure: the queue or the database may be away for a while.
func forever(
	ctx context.Context, name string, store *Store, js jetstream.JetStream,
	work func(context.Context, *Store, jetstream.JetStream) error,
) {
	for ctx.Err() == nil {
		err := openStream(ctx, js)
		if err == nil {
			err = work(ctx, store, js)
		}
		if ctx.Err() == nil {
			slog.Warn("stopped, starting again", "work", name, "error", err)
			time.Sleep(500 * time.Millisecond)
		}
	}
}

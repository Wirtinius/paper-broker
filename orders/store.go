package main

import (
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

//go:embed schema.sql
var schema string

var (
	errConflict = errors.New("somebody else has already written an event with this number")
	errBusy     = errors.New("too many others write to this account right now")
)

const attempts = 10

// Store keeps the log of events, the outbox and the faults in PostgreSQL.
type Store struct {
	db *pgxpool.Pool
}

func openStore(ctx context.Context, url string) (*Store, error) {
	db, err := pgxpool.New(ctx, url)
	if err != nil {
		return nil, err
	}
	err = pgx.BeginFunc(ctx, db, func(tx pgx.Tx) error {
		// Several copies of the service may start at the same moment: one creates the tables, others wait
		if _, err := tx.Exec(ctx, "SELECT pg_advisory_xact_lock(1)"); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, schema)
		return err
	})
	if err != nil {
		db.Close()
		return nil, err
	}
	return &Store{db}, nil
}

// load reads the history of one account and counts the book from it.
func (s *Store) load(ctx context.Context, account string) (*Book, error) {
	rows, err := s.db.Query(ctx,
		"SELECT version, kind, data, happened_at FROM events WHERE account = $1 ORDER BY version", account)
	if err != nil {
		return nil, err
	}
	history, err := pgx.CollectRows(rows, pgx.RowToStructByPos[Event])
	if err != nil {
		return nil, err
	}
	return count(history), nil
}

// change reads the history, lets decide choose the next event, and saves it. If somebody else writes to the
// account in between, the number of our event is taken, and everything starts again with their event in the history.
//
// It returns false if there was nothing to do.
func (s *Store) change(
	ctx context.Context, account, step string, decide func(*Book) (Event, Command, bool),
) (bool, error) {
	for range attempts {
		book, err := s.load(ctx, account)
		if err != nil {
			return false, err
		}
		event, command, ok := decide(book)
		if !ok {
			return false, nil
		}
		event.Version = book.Version + 1
		if err = s.save(ctx, account, step, event, command); !errors.Is(err, errConflict) {
			return err == nil, err
		}
	}
	return false, errBusy
}

// save writes the event, the message about it and the next command in one transaction: all of them or none.
func (s *Store) save(ctx context.Context, account, step string, event Event, command Command) error {
	err := pgx.BeginFunc(ctx, s.db, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx,
			"INSERT INTO events (account, version, kind, data) VALUES ($1, $2, $3, $4) RETURNING happened_at",
			account, event.Version, event.Kind, event.Data).Scan(&event.HappenedAt)
		if err != nil {
			return err
		}
		news := struct {
			Source  string `json:"source"`
			Account string `json:"account"`
			Event
		}{"orders", account, event}
		key := fmt.Sprintf("orders:%s:%d", account, event.Version)
		if err := send(ctx, tx, account, "events.orders."+account+"."+event.Kind, key, news); err != nil {
			return err
		}
		if command.Do != "" {
			body := map[string]any{"account": account, "order": command.Order}
			if command.Amount > 0 {
				body["amount"] = command.Amount
			}
			key := fmt.Sprintf("%s:%s", command.Do, command.Order)
			if err := send(ctx, tx, account, "commands.wallet."+command.Do, key, body); err != nil {
				return err
			}
		}
		_, err = reach(ctx, tx, account, step, "after")
		return err
	})
	var pgError *pgconn.PgError
	if errors.As(err, &pgError) && pgError.Code == "23505" && pgError.TableName == "events" {
		return errConflict
	}
	return err
}

func send(ctx context.Context, tx pgx.Tx, account, subject, key string, body any) error {
	text, err := json.Marshal(body)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, "INSERT INTO outbox (account, subject, key, body) VALUES ($1, $2, $3, $4)",
		account, subject, key, text)
	return err
}

// Message is one row of the outbox.
type Message struct {
	ID      int64
	Subject string
	Key     string
	Body    []byte
}

// waiting returns the messages to send, the oldest first. A broken service sends nothing.
func (s *Store) waiting(ctx context.Context) ([]Message, error) {
	rows, err := s.db.Query(ctx, `
		SELECT id, subject, key, body FROM outbox
		WHERE account NOT IN (SELECT account FROM faults WHERE broken_at > now() - $1::interval)
		ORDER BY id LIMIT 100`, repairedAfter)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowToStructByPos[Message])
}

func (s *Store) forget(ctx context.Context, messages []Message) error {
	ids := make([]int64, len(messages))
	for i, message := range messages {
		ids[i] = message.ID
	}
	_, err := s.db.Exec(ctx, "DELETE FROM outbox WHERE id = ANY($1)", ids)
	return err
}

func (s *Store) ping(ctx context.Context) error {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	return s.db.Ping(ctx)
}

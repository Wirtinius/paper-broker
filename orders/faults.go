package main

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// This file breaks the service for one account, on purpose.
//
// A broken service answers 503, takes no messages and sends none, as if its process had died. There are two
// moments to die at: before the work of a step is saved, and after it is saved but before the queue hears about it.

// A visitor may leave without pressing "repair".
var repairedAfter = 3 * time.Minute

type Fault struct {
	Step   string `json:"step"`
	Moment string `json:"moment"`
	Broken bool   `json:"broken"`
	Knocks int    `json:"knocks"`
}

type executor interface {
	Exec(ctx context.Context, sql string, arguments ...any) (pgconn.CommandTag, error)
}

func (s *Store) plan(ctx context.Context, account, step, moment string) error {
	_, err := s.db.Exec(ctx, `
		INSERT INTO faults (account, step, moment, broken_at) VALUES ($1, $2, $3, CASE WHEN $2 = 'now' THEN now() END)
		ON CONFLICT (account) DO UPDATE
		SET step = excluded.step, moment = excluded.moment, broken_at = excluded.broken_at, knocks = 0`,
		account, step, moment)
	return err
}

// repair switches the service on again. It returns how many times the queue came in vain.
func (s *Store) repair(ctx context.Context, account string) (knocks int, err error) {
	err = s.db.QueryRow(ctx, "DELETE FROM faults WHERE account = $1 RETURNING knocks", account).Scan(&knocks)
	if errors.Is(err, pgx.ErrNoRows) {
		return 0, nil
	}
	return knocks, err
}

// reach says that the work has come to this point. It breaks the service here if the visitor asked for it.
func reach(ctx context.Context, db executor, account, step, moment string) (bool, error) {
	done, err := db.Exec(ctx, `
		UPDATE faults SET broken_at = now(), knocks = 1
		WHERE account = $1 AND step = $2 AND moment = $3 AND broken_at IS NULL`, account, step, moment)
	return done.RowsAffected() > 0, err
}

// knock says that a message has arrived. It returns true if there is nobody to take it.
func (s *Store) knock(ctx context.Context, account string) (bool, error) {
	done, err := s.db.Exec(ctx, `
		UPDATE faults SET knocks = knocks + 1
		WHERE account = $1 AND broken_at > now() - $2::interval`, account, repairedAfter)
	return done.RowsAffected() > 0, err
}

// fault returns the fault of this account: a planned one, or one that is here already.
func (s *Store) fault(ctx context.Context, account string) (*Fault, error) {
	rows, err := s.db.Query(ctx, `
		SELECT step, moment, broken_at IS NOT NULL, knocks FROM faults
		WHERE account = $1 AND (broken_at IS NULL OR broken_at > now() - $2::interval)`, account, repairedAfter)
	if err != nil {
		return nil, err
	}
	fault, err := pgx.CollectExactlyOneRow(rows, pgx.RowToAddrOfStructByPos[Fault])
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	return fault, err
}

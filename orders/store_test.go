package main

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
)

// These tests need the PostgreSQL of docker-compose.yml. They make a database of their own.
var testStore *Store

func TestMain(m *testing.M) {
	ctx := context.Background()
	url := setting("DATABASE_URL", "postgresql://orders:orders@localhost:5436/orders")
	admin, err := pgx.Connect(ctx, url)
	if err != nil {
		fmt.Println("start the database first: docker compose up -d --wait postgres\n", err)
		os.Exit(1)
	}
	for _, sql := range []string{"DROP DATABASE IF EXISTS test_orders WITH (FORCE)", "CREATE DATABASE test_orders"} {
		if _, err := admin.Exec(ctx, sql); err != nil {
			panic(err)
		}
	}
	testStore, err = openStore(ctx, url[:strings.LastIndex(url, "/")]+"/test_orders")
	if err != nil {
		panic(err)
	}
	code := m.Run()
	testStore.db.Close()
	_ = admin.Close(ctx)
	os.Exit(code)
}

func newID() string {
	var b [16]byte
	_, _ = rand.Read(b[:])
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[0:4], b[4:6], b[6:8], b[8:10], b[10:])
}

func call(t *testing.T, method, path string, body any) (int, map[string]any) {
	t.Helper()
	text, isText := body.(string)
	if !isText {
		bytes, _ := json.Marshal(body)
		text = string(bytes)
	}
	recorder := httptest.NewRecorder()
	api{testStore}.handler().ServeHTTP(recorder, httptest.NewRequest(method, path, strings.NewReader(text)))
	var reply map[string]any
	_ = json.Unmarshal(recorder.Body.Bytes(), &reply)
	return recorder.Code, reply
}

func placeOrder(t *testing.T, account, order string, shares int) int {
	t.Helper()
	code, _ := call(t, "POST", "/accounts/"+account+"/orders",
		map[string]any{"order": order, "company": "saiga", "shares": shares})
	return code
}

// wallet delivers an answer of the wallet, as the queue does.
func wallet(t *testing.T, account, order, answer string) bool {
	t.Helper()
	body := fmt.Sprintf(`{"source": "wallet", "account": %q, "version": 1, "data": {"order": %q}}`, account, order)
	done, err := do(t.Context(), testStore, "events.wallet."+account+"."+answer, []byte(body))
	if err != nil {
		t.Fatal(err)
	}
	return done
}

func kinds(t *testing.T, account string) string {
	t.Helper()
	rows, err := testStore.db.Query(t.Context(), "SELECT kind FROM events WHERE account = $1 ORDER BY version", account)
	if err != nil {
		t.Fatal(err)
	}
	all, err := pgx.CollectRows(rows, pgx.RowTo[string])
	if err != nil {
		t.Fatal(err)
	}
	return strings.Join(all, " ")
}

func outbox(t *testing.T, account string) string {
	t.Helper()
	messages, err := testStore.waiting(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	var subjects []string
	for _, message := range messages {
		if strings.Contains(string(message.Body), account) {
			subjects = append(subjects, message.Subject)
		}
	}
	return strings.Join(subjects, " ")
}

func equal(t *testing.T, got, want any) {
	t.Helper()
	if got != want {
		t.Fatalf("\n got: %v\nwant: %v", got, want)
	}
}

func TestEventMessageAndCommandAreSavedTogether(t *testing.T) {
	account, order := newID(), newID()
	equal(t, placeOrder(t, account, order, 3), 201)
	equal(t, kinds(t, account), "OrderPlaced")
	equal(t, outbox(t, account), "events.orders."+account+".OrderPlaced commands.wallet.hold")
}

func TestRepeatedRequestPlacesOneOrder(t *testing.T) {
	account, order := newID(), newID()
	equal(t, placeOrder(t, account, order, 3), 201)
	equal(t, placeOrder(t, account, order, 3), 200)
	equal(t, kinds(t, account), "OrderPlaced")
}

func TestFullAccountTakesNoMoreOrders(t *testing.T) {
	defer func(before int) { maxOrders = before }(maxOrders)
	maxOrders = 2
	account, first := newID(), newID()
	equal(t, placeOrder(t, account, first, 1), 201)
	equal(t, placeOrder(t, account, newID(), 1), 201)
	equal(t, placeOrder(t, account, newID(), 1), 409)
	equal(t, placeOrder(t, account, first, 1), 200) // a repeat of an old request is not a new order
	equal(t, kinds(t, account), "OrderPlaced OrderPlaced")
	equal(t, wallet(t, account, first, "MoneyHeld"), true) // the purchase that is on its way goes on
	equal(t, kinds(t, account), "OrderPlaced OrderPlaced SharesIssued")
}

func TestEightRequestsAtOnce(t *testing.T) {
	account, same := newID(), newID()
	var work sync.WaitGroup
	for i := range 8 {
		order := newID()
		if i%2 == 0 {
			order = same // four of the eight are the same click
		}
		work.Go(func() { placeOrder(t, account, order, 1) })
	}
	work.Wait()
	equal(t, kinds(t, account), strings.TrimSpace(strings.Repeat("OrderPlaced ", 5)))
}

func TestWholePurchase(t *testing.T) {
	account, order := newID(), newID()
	placeOrder(t, account, order, 3)
	for _, answer := range []string{"MoneyHeld", "MoneyHeld", "MoneyCharged", "MoneyCharged"} {
		if !wallet(t, account, order, answer) {
			t.Fatal("the message was not taken")
		}
	}
	equal(t, kinds(t, account), "OrderPlaced SharesIssued OrderFilled")

	_, reply := call(t, "GET", "/accounts/"+account, "")
	equal(t, reply["orders"].([]any)[0].(map[string]any)["step"], "filled")
	equal(t, reply["left"].(map[string]any)["saiga"], 497.0)
}

// The service dies at every step, before and after it has saved its work.
func TestDeathAtEveryStep(t *testing.T) {
	whole := "OrderPlaced SharesIssued OrderFilled"
	tests := []struct{ step, moment, answer, saved string }{
		{"issue", "before", "MoneyHeld", "OrderPlaced"},
		{"issue", "after", "MoneyHeld", "OrderPlaced SharesIssued"},
		{"finish", "before", "MoneyCharged", "OrderPlaced SharesIssued"},
		{"finish", "after", "MoneyCharged", whole},
	}
	for _, test := range tests {
		t.Run(test.step+" "+test.moment, func(t *testing.T) {
			account, order := newID(), newID()
			placeOrder(t, account, order, 3)
			code, _ := call(t, "PUT", "/accounts/"+account+"/fault",
				map[string]string{"step": test.step, "moment": test.moment})
			equal(t, code, 200)
			if test.answer == "MoneyCharged" {
				wallet(t, account, order, "MoneyHeld")
			}

			for range 3 {
				if wallet(t, account, order, test.answer) {
					t.Fatal("a dead service has taken a message")
				}
			}
			equal(t, kinds(t, account), test.saved)
			equal(t, outbox(t, account), "")
			code, reply := call(t, "GET", "/accounts/"+account, "")
			equal(t, code, 503)
			equal(t, reply["fault"].(map[string]any)["knocks"], 3.0)

			_, reply = call(t, "DELETE", "/accounts/"+account+"/fault", "")
			equal(t, reply["knocks"], 3.0)
			for _, answer := range []string{test.answer, "MoneyCharged"} {
				if !wallet(t, account, order, answer) {
					t.Fatal("the message was not taken after the repair")
				}
			}
			equal(t, kinds(t, account), whole)
		})
	}
}

func TestOneBrokenAccountDoesNotStopTheOthers(t *testing.T) {
	broken, other := newID(), newID()
	call(t, "PUT", "/accounts/"+broken+"/fault", map[string]string{"step": "now", "moment": "before"})
	equal(t, placeOrder(t, broken, newID(), 1), 503)
	equal(t, placeOrder(t, other, newID(), 1), 201)
}

func TestVisitorWhoLeavesDoesNotBreakTheServiceForEver(t *testing.T) {
	account := newID()
	call(t, "PUT", "/accounts/"+account+"/fault", map[string]string{"step": "now", "moment": "before"})
	normal := repairedAfter
	repairedAfter = time.Nanosecond
	defer func() { repairedAfter = normal }()
	equal(t, placeOrder(t, account, newID(), 1), 201)
	_, reply := call(t, "GET", "/accounts/"+account, "")
	equal(t, reply["fault"], nil)
}

func TestPostgresRefusesToChangeEvents(t *testing.T) {
	account := newID()
	placeOrder(t, account, newID(), 1)
	for _, sql := range []string{"UPDATE events SET kind = 'x' WHERE account = $1", "DELETE FROM events WHERE account = $1"} {
		if _, err := testStore.db.Exec(t.Context(), sql, account); err == nil ||
			!strings.Contains(err.Error(), "never changed or deleted") {
			t.Fatalf("%s: %v", sql, err)
		}
	}
}

func TestWrongInput(t *testing.T) {
	account, order := newID(), newID()
	for _, body := range []any{
		"", "[]", "not json", "{}",
		map[string]any{"order": "1", "company": "saiga", "shares": 1},
		map[string]any{"order": order, "company": "nobody", "shares": 1},
		map[string]any{"order": order, "company": "saiga", "shares": 0},
		map[string]any{"order": order, "company": "saiga", "shares": -3},
		map[string]any{"order": order, "company": "saiga", "shares": 1001},
		map[string]any{"order": order, "company": "saiga", "shares": 1.5},
	} {
		if code, _ := call(t, "POST", "/accounts/"+account+"/orders", body); code != http.StatusBadRequest {
			t.Errorf("%v: %d", body, code)
		}
	}
	for _, path := range []string{"/accounts/1", "/accounts/" + strings.ToUpper(newID()) + "x"} {
		if code, _ := call(t, "GET", path, ""); code != http.StatusBadRequest {
			t.Errorf("%s: %d", path, code)
		}
	}
	equal(t, kinds(t, account), "")
}

func TestUnreadableMessages(t *testing.T) {
	for _, body := range []string{"not json", "{}", "[]", `{"account": "1", "data": {"order": "a"}}`} {
		if _, err := do(t.Context(), testStore, "events.wallet.x.MoneyHeld", []byte(body)); err == nil {
			t.Errorf("%s: no error", body)
		}
	}
	if done, err := do(t.Context(), testStore, "events.wallet.x.MoneyDeposited", []byte("{}")); !done || err != nil {
		t.Errorf("a deposit is not about any order: %v %v", done, err)
	}
}

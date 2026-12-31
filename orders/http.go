package main

import (
	"encoding/json"
	"log/slog"
	"net/http"
	"regexp"
)

const maxShares = 1000

// In one account. Every request counts all of them, so there has to be an end.
var maxOrders = 100

var uuid = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)

func isUUID(text string) bool { return uuid.MatchString(text) }

type api struct {
	store *Store
}

func (a api) handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", a.health)
	mux.HandleFunc("GET /companies", func(w http.ResponseWriter, _ *http.Request) { answer(w, 200, companies) })
	mux.HandleFunc("GET /accounts/{account}", a.show)
	mux.HandleFunc("POST /accounts/{account}/orders", a.place)
	mux.HandleFunc("PUT /accounts/{account}/fault", a.breakIt)
	mux.HandleFunc("DELETE /accounts/{account}/fault", a.repair)
	return mux
}

func (a api) health(w http.ResponseWriter, r *http.Request) {
	if err := a.store.ping(r.Context()); err != nil {
		fail(w, err)
		return
	}
	answer(w, 200, map[string]string{"status": "ok"})
}

func (a api) show(w http.ResponseWriter, r *http.Request) {
	if account, ok := a.open(w, r); ok {
		a.showBook(w, r, account, 200)
	}
}

func (a api) place(w http.ResponseWriter, r *http.Request) {
	var order struct {
		Order   string // made by the client, so a repeated request is recognised
		Company string
		Shares  int
	}
	if !read(w, r, &order) {
		return
	}
	company, known := findCompany(order.Company)
	if !isUUID(order.Order) || !known || order.Shares < 1 || order.Shares > maxShares {
		refuse(w, "Wrong input: an order needs a number, a company and 1 to 1000 shares")
		return
	}
	account, ok := a.open(w, r)
	if !ok {
		return
	}
	full := false
	isNew, err := a.store.change(r.Context(), account, "place", func(book *Book) (Event, Command, bool) {
		if full = len(book.Orders) >= maxOrders && book.find(order.Order) == nil; full {
			return Event{}, Command{}, false
		}
		return book.place(order.Order, company, order.Shares)
	})
	if err != nil {
		fail(w, err)
		return
	}
	if full {
		answer(w, 409, map[string]string{"error": "This account is full. Start with an empty one."})
		return
	}
	status := 200
	if isNew {
		status = 201
	}
	a.showBook(w, r, account, status)
}

func (a api) breakIt(w http.ResponseWriter, r *http.Request) {
	var fault Fault
	if !read(w, r, &fault) {
		return
	}
	steps := map[string]bool{"now": true, "issue": true, "finish": true}
	if !steps[fault.Step] || (fault.Moment != "before" && fault.Moment != "after") || !isUUID(r.PathValue("account")) {
		refuse(w, "Wrong input: step is now, issue or finish, moment is before or after")
		return
	}
	if err := a.store.plan(r.Context(), r.PathValue("account"), fault.Step, fault.Moment); err != nil {
		fail(w, err)
		return
	}
	answer(w, 200, map[string]any{"fault": Fault{fault.Step, fault.Moment, fault.Step == "now", 0}})
}

func (a api) repair(w http.ResponseWriter, r *http.Request) {
	if !isUUID(r.PathValue("account")) {
		refuse(w, "Wrong account")
		return
	}
	knocks, err := a.store.repair(r.Context(), r.PathValue("account"))
	if err != nil {
		fail(w, err)
		return
	}
	answer(w, 200, map[string]any{"fault": nil, "knocks": knocks})
}

// open returns the account of the request, unless the service is broken for it.
func (a api) open(w http.ResponseWriter, r *http.Request) (string, bool) {
	account := r.PathValue("account")
	if !isUUID(account) {
		refuse(w, "Wrong account")
		return "", false
	}
	fault, err := a.store.fault(r.Context(), account)
	if err != nil {
		fail(w, err)
		return "", false
	}
	if fault != nil && fault.Broken {
		answer(w, 503, map[string]any{"error": "The orders service is down", "fault": fault})
		return "", false
	}
	return account, true
}

func (a api) showBook(w http.ResponseWriter, r *http.Request, account string, status int) {
	book, err := a.store.load(r.Context(), account)
	if err != nil {
		fail(w, err)
		return
	}
	fault, err := a.store.fault(r.Context(), account)
	if err != nil {
		fail(w, err)
		return
	}
	left := map[string]int{}
	for _, company := range companies {
		left[company.ID] = book.left(company)
	}
	orders := book.Orders
	if orders == nil {
		orders = []*Order{}
	}
	answer(w, status, map[string]any{"version": book.Version, "orders": orders, "left": left, "fault": fault})
}

func read(w http.ResponseWriter, r *http.Request, into any) bool {
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 10_000)).Decode(into); err != nil {
		refuse(w, "Wrong input: "+err.Error())
		return false
	}
	return true
}

func answer(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body) // the client may be gone, there is nobody to tell
}

func refuse(w http.ResponseWriter, reason string) {
	answer(w, 400, map[string]string{"error": reason})
}

func fail(w http.ResponseWriter, err error) {
	slog.Error("request failed", "error", err)
	answer(w, 500, map[string]string{"error": "Something went wrong, try again"})
}

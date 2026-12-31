package main

import (
	"fmt"
	"time"
)

// Step says where one order stands and what it is waiting for.
type Step string

const (
	Placed   Step = "placed"   // the wallet has to hold the money
	Issued   Step = "issued"   // the visitor has the shares, the wallet has to charge the money
	Refused  Step = "refused"  // there are no shares, the wallet has to release the money
	Filled   Step = "filled"   // over: shares bought, money charged
	Rejected Step = "rejected" // over: nothing bought, nothing charged
)

// Event is one line of the log.
type Event struct {
	Version    int       `json:"version"`
	Kind       string    `json:"kind"`
	Data       Data      `json:"data"`
	HappenedAt time.Time `json:"happened_at"`
}

type Data struct {
	Order   string `json:"order"`
	Company string `json:"company,omitempty"`
	Shares  int    `json:"shares,omitempty"`
	Price   int    `json:"price,omitempty"`  // cents for one share
	Amount  int    `json:"amount,omitempty"` // cents for the whole order
	Reason  string `json:"reason,omitempty"`
}

// Command is what the wallet has to do next: hold, charge or release. No name means nothing to do.
type Command struct {
	Do     string
	Order  string
	Amount int
}

type Order struct {
	ID       string    `json:"order"`
	Company  string    `json:"company"`
	Shares   int       `json:"shares"`
	Price    int       `json:"price"`
	Amount   int       `json:"amount"`
	Step     Step      `json:"step"`
	Reason   string    `json:"reason,omitempty"`
	PlacedAt time.Time `json:"placed_at"`
}

// Book is everything this service knows about one visitor. It is not stored, it is counted from the events.
type Book struct {
	Version int
	Orders  []*Order // the oldest first
	Sold    map[string]int
}

func count(history []Event) *Book {
	book := &Book{Sold: map[string]int{}}
	for _, event := range history {
		book.apply(event)
	}
	return book
}

func (b *Book) apply(event Event) {
	b.Version = event.Version
	data := event.Data
	if event.Kind == "OrderPlaced" {
		b.Orders = append(b.Orders, &Order{
			ID: data.Order, Company: data.Company, Shares: data.Shares, Price: data.Price, Amount: data.Amount,
			Step: Placed, PlacedAt: event.HappenedAt,
		})
		return
	}
	order := b.find(data.Order)
	switch event.Kind {
	case "SharesIssued":
		order.Step = Issued
		b.Sold[order.Company] += order.Shares
	case "SharesRefused":
		order.Step, order.Reason = Refused, data.Reason
	case "OrderFilled":
		order.Step = Filled
	case "OrderRejected":
		order.Step, order.Reason = Rejected, data.Reason
	}
}

func (b *Book) find(id string) *Order {
	for _, order := range b.Orders {
		if order.ID == id {
			return order
		}
	}
	return nil
}

func (b *Book) left(company Company) int {
	return company.Supply - b.Sold[company.ID]
}

// place starts a purchase. ok is false if this order is in the book already.
func (b *Book) place(id string, company Company, shares int) (event Event, command Command, ok bool) {
	if b.find(id) != nil {
		return Event{}, Command{}, false
	}
	amount := company.Price * shares
	data := Data{Order: id, Company: company.ID, Shares: shares, Price: company.Price, Amount: amount}
	return Event{Kind: "OrderPlaced", Data: data}, Command{Do: "hold", Order: id, Amount: amount}, true
}

// react takes an answer of the wallet and moves the purchase one step on: one event to write down and,
// if the purchase is not over, the next command for the wallet.
//
// ok is false when the order does not wait for this answer. That happens when the queue brings the same
// answer twice: the step is done already, and doing it again would give the visitor free shares.
func (b *Book) react(answer, id string, reason string) (event Event, command Command, ok bool) {
	order := b.find(id)
	if order == nil {
		return Event{}, Command{}, false
	}
	data := Data{Order: id}

	switch {
	case order.Step == Placed && answer == "MoneyHeld":
		company, _ := findCompany(order.Company)
		if left := b.left(company); left < order.Shares {
			data.Reason = noShares(left)
			return Event{Kind: "SharesRefused", Data: data}, Command{Do: "release", Order: id}, true
		}
		data.Company, data.Shares, data.Price = order.Company, order.Shares, order.Price
		return Event{Kind: "SharesIssued", Data: data}, Command{Do: "charge", Order: id}, true

	case order.Step == Placed && answer == "HoldRefused":
		data.Reason = reason
		return Event{Kind: "OrderRejected", Data: data}, Command{}, true

	case order.Step == Issued && answer == "MoneyCharged":
		return Event{Kind: "OrderFilled", Data: data}, Command{}, true

	case order.Step == Refused && answer == "MoneyReleased":
		data.Reason = order.Reason
		return Event{Kind: "OrderRejected", Data: data}, Command{}, true
	}
	return Event{}, Command{}, false
}

func noShares(left int) string {
	switch left {
	case 0:
		return "no shares left"
	case 1:
		return "only 1 share left"
	}
	return fmt.Sprintf("only %d shares left", left)
}

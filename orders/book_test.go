package main

import (
	"math/rand/v2"
	"testing"
)

// next writes the event into the book, as the database would do.
func (b *Book) next(event Event) {
	event.Version = b.Version + 1
	b.apply(event)
}

func buy(t *testing.T, book *Book, id, company string, shares int) Command {
	t.Helper()
	found, ok := findCompany(company)
	if !ok {
		t.Fatalf("no company %q", company)
	}
	event, command, ok := book.place(id, found, shares)
	if !ok {
		t.Fatalf("order %q was not placed", id)
	}
	book.next(event)
	return command
}

func TestPurchaseStepByStep(t *testing.T) {
	type step struct {
		answer  string // what the wallet says
		event   string // what we write down, empty if nothing
		command string // what we ask the wallet to do next
		stands  Step
	}
	tests := []struct {
		name  string
		steps []step
	}{
		{"everything goes well", []step{
			{"MoneyHeld", "SharesIssued", "charge", Issued},
			{"MoneyCharged", "OrderFilled", "", Filled},
		}},
		{"not enough money", []step{
			{"HoldRefused", "OrderRejected", "", Rejected},
		}},
		{"every answer comes twice", []step{
			{"MoneyHeld", "SharesIssued", "charge", Issued},
			{"MoneyHeld", "", "", Issued},
			{"MoneyCharged", "OrderFilled", "", Filled},
			{"MoneyCharged", "", "", Filled},
			{"MoneyHeld", "", "", Filled},
		}},
		{"answers that do not fit are ignored", []step{
			{"MoneyCharged", "", "", Placed},
			{"MoneyReleased", "", "", Placed},
			{"SomethingNew", "", "", Placed},
			{"MoneyHeld", "SharesIssued", "charge", Issued},
			{"HoldRefused", "", "", Issued},
			{"MoneyReleased", "", "", Issued},
		}},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			book := count(nil)
			if command := buy(t, book, "a", "saiga", 3); command != (Command{"hold", "a", 3 * 42_00}) {
				t.Fatalf("first command: %+v", command)
			}
			for _, step := range test.steps {
				event, command, ok := book.react(step.answer, "a", "")
				if event.Kind != step.event || command.Do != step.command || ok != (step.event != "") {
					t.Fatalf("after %s: event %q, command %q, ok %v", step.answer, event.Kind, command.Do, ok)
				}
				if ok {
					book.next(event)
				}
				if stands := book.find("a").Step; stands != step.stands {
					t.Fatalf("after %s the order stands at %q, not at %q", step.answer, stands, step.stands)
				}
			}
		})
	}
}

func TestNoSharesLeftReturnsTheMoney(t *testing.T) {
	book := count(nil)
	buy(t, book, "a", "tamga", 4) // five are on sale
	buy(t, book, "b", "tamga", 2)
	first, _, _ := book.react("MoneyHeld", "a", "")
	book.next(first)

	event, command, _ := book.react("MoneyHeld", "b", "")
	if event.Kind != "SharesRefused" || event.Data.Reason != "only 1 share left" || command.Do != "release" {
		t.Fatalf("%+v %+v", event, command)
	}
	book.next(event)
	event, command, _ = book.react("MoneyReleased", "b", "")
	if event.Kind != "OrderRejected" || event.Data.Reason != "only 1 share left" || command.Do != "" {
		t.Fatalf("%+v %+v", event, command)
	}
	if book.Sold["tamga"] != 4 {
		t.Fatalf("sold %d", book.Sold["tamga"])
	}
}

func TestTheSameOrderIsPlacedOnce(t *testing.T) {
	book := count(nil)
	buy(t, book, "a", "saiga", 3)
	company, _ := findCompany("saiga")
	if _, _, ok := book.place("a", company, 3); ok {
		t.Fatal("placed twice")
	}
}

func TestAnswerAboutAnUnknownOrder(t *testing.T) {
	if _, _, ok := count(nil).react("MoneyHeld", "nobody", ""); ok {
		t.Fatal("moved an order that does not exist")
	}
}

// In 500 random runs answers come late, repeated and mixed. At the end every order is over, and never are more
// shares sold than there were.
func TestAnyOrderOfAnswersEndsWell(t *testing.T) {
	random := rand.New(rand.NewPCG(7, 7))
	next := map[string]string{"charge": "MoneyCharged", "release": "MoneyReleased"}
	for range 500 {
		book := count(nil)
		type message struct{ answer, order string }
		var queue []message
		for _, id := range []string{"a", "b", "c", "d"} {
			buy(t, book, id, "tamga", 1+random.IntN(4))
			answer := "MoneyHeld"
			if random.IntN(4) == 0 {
				answer = "HoldRefused"
			}
			queue = append(queue, message{answer, id})
		}
		for len(queue) > 0 {
			i := random.IntN(len(queue))
			got := queue[i]
			if random.IntN(3) > 0 { // sometimes the queue forgets to forget, and the message comes again
				queue = append(queue[:i], queue[i+1:]...)
			}
			event, command, ok := book.react(got.answer, got.order, "")
			if ok {
				book.next(event)
			}
			if command.Do != "" {
				queue = append(queue, message{next[command.Do], command.Order})
			}
		}
		company, _ := findCompany("tamga")
		if book.left(company) < 0 {
			t.Fatalf("sold %d of %d", book.Sold["tamga"], company.Supply)
		}
		for _, order := range book.Orders {
			if order.Step != Filled && order.Step != Rejected {
				t.Fatalf("order %s hangs at %q", order.ID, order.Step)
			}
		}
	}
}

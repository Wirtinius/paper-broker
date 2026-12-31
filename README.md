# Paper Broker

[![tests](https://github.com/Wirtinius/paper-broker/actions/workflows/tests.yml/badge.svg)](https://github.com/Wirtinius/paper-broker/actions/workflows/tests.yml)

A broker with play money, built for practice. You buy shares of made-up companies, and three small services carry every purchase. You can switch one of them off in the middle of a purchase, repair it, and go back to any moment in the past.

![A purchase that is stuck: the wallet has taken the money and went off before it could tell anybody](docs/page.png)

The question behind it: the money and the shares live in different databases, so no transaction covers both. What happens to a purchase if a service dies halfway?

## What it guarantees

- A purchase that was accepted ends as `filled` or `rejected`, even if a service, the queue or the database goes down on the way.
- The money is taken once, and only for shares that were issued. If there are no shares, the held money comes back.
- History is never rewritten. The portfolio at any moment in the past is counted from the events, and it is the same every time.

## How it works

```mermaid
flowchart LR
    page([Page]) --> orders & wallet & portfolio
    orders["<b>Orders</b>, Go<br>leads the purchase<br>its own PostgreSQL"]
    wallet["<b>Wallet</b>, Django<br>holds and charges money<br>its own PostgreSQL"]
    portfolio["<b>Portfolio</b>, FastAPI<br>counts and rewinds<br>its own PostgreSQL"]
    orders <-- commands, answers --> queue
    wallet <-- commands, answers --> queue
    portfolio -- reads every event --- queue
    queue["<b>NATS JetStream</b><br>keeps a message<br>until it is confirmed"]
```

The services do not call each other. If one of them is down, the messages for it wait in the queue.

1. **Orders** leads the purchase. It knows the steps, and it knows how to go back: if there are no shares left, it asks the wallet to release the money.
2. **Wallet** holds, charges or releases money. It does not know what a share is.
3. **Portfolio** copies the events of both and answers what you own now, or owned after any event. A purchase does not need it.

One purchase:

```mermaid
sequenceDiagram
    participant O as orders (Go)
    participant W as wallet (Django)
    participant P as portfolio (FastAPI)
    Note over O: OrderPlaced
    O->>W: hold the money
    Note over W: MoneyHeld
    W->>O: MoneyHeld
    Note over O: SharesIssued
    O->>W: charge the money
    Note over W: MoneyCharged
    W->>O: MoneyCharged
    Note over O: OrderFilled
    O-->>P: every event
    W-->>P: every event
```

The boxes are events, the arrows are messages. A service only adds events to its database and never changes them.

Every step is one transaction: the event and the messages that follow from it are saved together. A loop in the same service sends the messages, waits until the queue has them on disk, and only then deletes them.

## Run it

You need Docker 25 or newer. The first start also builds the images.

```bash
docker compose up
```

Then open http://localhost:5195, add play money and buy something. A cross in the picture breaks a service at that place, for your account only. `docker compose down -v` removes everything again.

## Where to start reading

- [`orders/book.go`](orders/book.go): `place` and `react` are the whole purchase, without a database or a queue.
- [`wallet/accounts/service.py`](wallet/accounts/service.py): `change` reads the history, decides, and saves the event and its message together.
- [`portfolio/app/count.py`](portfolio/app/count.py): the portfolio, counted from events, now or at any moment in the past.
- [`tests/test_break.py`](tests/test_break.py): what happens to a purchase when a service breaks at each step.

## Tests

The first command breaks a purchase at every step, before and after the work of this step is saved. The second one kills containers with `SIGKILL` while ten visitors are buying. They need the running system and [uv](https://docs.astral.sh/uv/).

```bash
cd tests
uv run pytest -n 8
uv run pytest -m kill -s
```

One run on a laptop:

```text
wallet-worker killed: 60 purchases, the longest took 2.9 s, the books are right
orders killed: 60 purchases, the longest took 1.9 s, the books are right
portfolio killed: 60 purchases, the longest took 0.1 s, the books are right
nats killed: 60 purchases, the longest took 1.8 s, the books are right
postgres killed: 60 purchases, the longest took 2.1 s, the books are right
```

The container stays dead for a second, and usually a purchase takes about 0.1 s. "The books are right" means: free, held and paid money add up to what was put in, every filled order was charged once, and the wallet and the portfolio agree to the cent. The checks are in [`tests/visitor.py`](tests/visitor.py).

Each service has its own tests too. They need only PostgreSQL: `docker compose up -d --wait postgres`.

```bash
cd wallet && uv run pytest
cd portfolio && uv run pytest
cd orders && go test -race ./...
```

## Decisions

**Why events and not a balance column?** `balance = 700` does not say why. The events do, and they also know what it was yesterday. The price: a service reads the whole history of an account to answer one question. With 1,000 events that takes about 4 ms on a laptop. An account with a very long history would need snapshots.

**What if two requests want to spend the same dollar?** The events of an account are numbered, and the database accepts every number once. Both requests have read six events and want to write number seven. One succeeds. The other reads the history again, now with seven events, and decides again.

**Why an outbox?** Saving an event and then publishing it leaves a gap: a crash between the two loses the message, and the purchase waits for ever. With one transaction there is no gap. The price is that a message can arrive twice, so every service first looks whether the step is done already.

**Why is "not enough money" an event too?** The same command may come twice. Without a line in the log the wallet could answer "no" now and "yes" a second later, after a deposit. The order would be rejected, and the money held for ever.

**How do the events of two services get one order?** Not by time: two clocks never agree. All events pass through one stream, and their place in it is their order. A cause always stands before its effect. A message can still overtake an earlier one that waits for its second try, so the portfolio takes a message only as a signal and reads the events from the stream one after another.

**Why does Orders lead?** The services could also just react to each other's events. But then nobody knows the whole way, and nobody can say where a purchase is stuck.

**What if one visitor asks for too much?** nginx at the front door lets one address send 30 requests a second and change one thing a second, with some room for quick clicks. The address comes from Cloudflare, so there is no limit on your own computer. An account takes 100 purchases, because every request counts its whole history.

**Are three services needed here?** No. One service with one database would do all this in one transaction, and that is what I would build for a real product of this size. Separate services pay off when different teams own the money and the trading, or when one part must work while another is down. This project is about the price of that.

## What is missing

- Sign-in. Your account is a random number in your browser, and whoever knows the number can use it.
- A cleanup of old accounts. A public copy needs one.
- A timer in Orders that asks again when a purchase stands still for a minute. If the disk of the queue dies, the messages in it are gone, and nobody repeats them.
- Metrics. The first two alerts would be the age of the oldest message in an outbox, and the number of purchases that are not over after a minute.
- Selling shares, and prices that move.

-- A copy of the events of the other services. Nothing else is stored: the portfolio is counted from them.
CREATE TABLE IF NOT EXISTS events (
    position    bigint      NOT NULL, -- the place in the queue: one order for the events of all services
    source      text        NOT NULL, -- wallet or orders
    account     uuid        NOT NULL,
    version     integer     NOT NULL,
    kind        text        NOT NULL,
    data        jsonb       NOT NULL,
    happened_at timestamptz NOT NULL,
    PRIMARY KEY (account, position),
    UNIQUE (account, source, version) -- the same event may come twice, it is kept once
);

CREATE TABLE IF NOT EXISTS faults (
    account   uuid PRIMARY KEY,
    broken_at timestamptz NOT NULL DEFAULT now(),
    knocks    integer     NOT NULL DEFAULT 0
);

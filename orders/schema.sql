CREATE TABLE IF NOT EXISTS events (
    account     uuid        NOT NULL,
    version     integer     NOT NULL, -- 1, 2, 3 and so on inside one account
    kind        text        NOT NULL,
    data        jsonb       NOT NULL,
    happened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (account, version)    -- two processes cannot both write number 7
);

CREATE OR REPLACE FUNCTION events_are_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'events are never changed or deleted, write a new one instead';
END $$;

CREATE OR REPLACE TRIGGER append_only BEFORE UPDATE OR DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION events_are_append_only();

-- Messages that wait for the queue, saved in the same transaction as the event
CREATE TABLE IF NOT EXISTS outbox (
    id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account uuid  NOT NULL,
    subject text  NOT NULL,
    key     text  NOT NULL, -- the queue drops a second message with the same key
    body    jsonb NOT NULL
);

-- The "break it" button of the page: the service is broken for one account, other accounts go on
CREATE TABLE IF NOT EXISTS faults (
    account   uuid PRIMARY KEY,
    step      text NOT NULL,              -- the step at which the service stops, or 'now'
    moment    text NOT NULL,              -- 'before' or 'after' the work of this step is saved
    broken_at timestamptz,                -- empty while the step has not been reached
    knocks    integer NOT NULL DEFAULT 0  -- how many times the queue came with a message in vain
);

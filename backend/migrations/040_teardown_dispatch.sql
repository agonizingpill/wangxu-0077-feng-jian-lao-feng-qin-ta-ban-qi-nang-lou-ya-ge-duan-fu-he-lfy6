CREATE TABLE dispatch_shifts (
    shift text PRIMARY KEY,
    quota int NOT NULL DEFAULT 3 CHECK (quota BETWEEN 1 AND 9)
);
CREATE TABLE teardown_orders (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shift text NOT NULL REFERENCES dispatch_shifts(shift),
    bellows_code text NOT NULL REFERENCES organ_bellows(code),
    trace_code text NOT NULL UNIQUE REFERENCES leakage_findings(trace_code),
    reason text NOT NULL,
    score double precision NOT NULL,
    claimed_by text NOT NULL REFERENCES users(username),
    claimed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (shift, bellows_code)
);
CREATE TABLE teardown_results (
    order_id bigint PRIMARY KEY REFERENCES teardown_orders(id),
    actual_leak boolean NOT NULL,
    note text NOT NULL,
    reported_by text NOT NULL REFERENCES users(username),
    reported_at timestamptz NOT NULL DEFAULT now()
);

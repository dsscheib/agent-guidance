CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    total_cents INTEGER NOT NULL CHECK (total_cents >= 0),
    delivered_at TEXT
);

CREATE TABLE order_history (
    id INTEGER PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    event_type TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);

CREATE TABLE daily_metrics (
    day TEXT PRIMARY KEY,
    delivered_count INTEGER NOT NULL DEFAULT 0,
    delivered_cents INTEGER NOT NULL DEFAULT 0,
    cancelled_count INTEGER NOT NULL DEFAULT 0
);

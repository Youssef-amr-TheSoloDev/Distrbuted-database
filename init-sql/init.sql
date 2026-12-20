-- Distributed Simple Banking Transfer System Schema
-- CockroachDB v23.1
-- UUID primary keys to prevent hotspots and ensure even data distribution across nodes

CREATE TABLE IF NOT EXISTS accounts (
    account_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_name STRING NOT NULL,
    balance DECIMAL NOT NULL DEFAULT 0.00
);

CREATE TABLE IF NOT EXISTS transactions (
    transaction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key UUID UNIQUE NOT NULL,
    from_account_id UUID NOT NULL REFERENCES accounts(account_id),
    to_account_id UUID NOT NULL REFERENCES accounts(account_id),
    amount DECIMAL NOT NULL,
    status STRING NOT NULL DEFAULT 'completed',
    created_at TIMESTAMP DEFAULT now()
);

-- Indexes for faster lookups during transfers and transaction history queries
CREATE INDEX IF NOT EXISTS idx_from_account ON transactions(from_account_id);
CREATE INDEX IF NOT EXISTS idx_to_account ON transactions(to_account_id);
CREATE INDEX IF NOT EXISTS idx_idempotency_key ON transactions(idempotency_key);
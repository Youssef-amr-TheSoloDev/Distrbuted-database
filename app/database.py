"""
Database layer with CockroachDB serialization failure retry logic
and idempotent transfer support.

This module wraps psycopg3 ConnectionPool and provides:
    1. A reusable @retry_on_serialization decorator that catches
       SerializationFailure (SQLSTATE 40001) and retries the
       transaction with exponential backoff + jitter.
    2. Idempotent fund transfers via idempotency_key checks before
       any balance mutation.
"""

import os
import time
import uuid
import logging
import random
from contextlib import contextmanager
from decimal import Decimal
from typing import Optional, Dict, Any, Callable

import psycopg
from psycopg.errors import SerializationFailure
from psycopg_pool import ConnectionPool
from functools import wraps

logger = logging.getLogger(__name__)

SERIALIZATION_ERROR_CODE = "40001"
MAX_RETRIES = 10
BASE_DELAY = 0.1
MAX_DELAY = 5.0


def _is_serialization_error(exc: Exception) -> bool:
    """Return True if the exception is a CockroachDB serialization failure (40001)."""
    if isinstance(exc, SerializationFailure):
        return True
    pgcode = getattr(exc, "pgcode", None)
    return pgcode == SERIALIZATION_ERROR_CODE


def _exponential_backoff(
    attempt: int,
    base_delay: float = BASE_DELAY,
    max_delay: float = MAX_DELAY,
) -> float:
    """Calculate exponential backoff delay with jitter to avoid thundering herd."""
    delay = min(base_delay * (2 ** attempt), max_delay)
    jitter = random.uniform(0, delay * 0.1)
    return delay + jitter


def retry_on_serialization(
    max_retries: int = MAX_RETRIES,
    base_delay: float = BASE_DELAY,
    max_delay: float = MAX_DELAY,
):
    """
    Decorator for retrying database transactions on CockroachDB serialization failures.

    The decorated function must accept a ``psycopg.Connection`` as its first positional
    argument. On ``SerializationFailure`` (SQLSTATE 40001), the transaction is rolled
    back and retried with exponential backoff plus jitter. Non-serialization errors are
    re-raised immediately without retry.

    Usage:
        @retry_on_serialization()
        def _transfer(conn, from_id, to_id, amount, idem_key):
            ... SQL statements ...
            return result
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(conn: psycopg.Connection, *args, **kwargs) -> Any:
            last_exception: Optional[Exception] = None
            for attempt in range(max_retries):
                try:
                    result = func(conn, *args, **kwargs)
                    conn.commit()
                    return result
                except SerializationFailure as exc:
                    conn.rollback()
                    last_exception = exc
                    delay = _exponential_backoff(attempt, base_delay, max_delay)
                    logger.warning(
                        "Serialization failure (40001) on attempt %d/%d. Retrying in %.2fs...",
                        attempt + 1, max_retries, delay,
                    )
                    time.sleep(delay)
                except Exception as exc:
                    conn.rollback()
                    if _is_serialization_error(exc):
                        last_exception = exc
                        delay = _exponential_backoff(attempt, base_delay, max_delay)
                        logger.warning(
                            "Serialization failure (pgcode=40001) on attempt %d/%d. Retrying in %.2fs...",
                            attempt + 1, max_retries, delay,
                        )
                        time.sleep(delay)
                    else:
                        raise
            logger.error("All %d retry attempts exhausted. Last error: %s", max_retries, last_exception)
            raise last_exception
        return wrapper
    return decorator


class Database:
    """Wrapper around psycopg3 ConnectionPool with retry logic for serialization failures."""

    def __init__(self):
        self.pool: Optional[ConnectionPool] = None

    def connect(self) -> None:
        """Initialize the connection pool to CockroachDB via HAProxy."""
        db_host = os.getenv("DB_HOST", "haproxy")
        db_port = int(os.getenv("DB_PORT", "5433"))
        db_user = os.getenv("DB_USER", "root")
        db_name = os.getenv("DB_NAME", "postgres")
        db_sslmode = os.getenv("DB_SSLMODE", "disable")

        conninfo = (
            f"host={db_host} "
            f"port={db_port} "
            f"user={db_user} "
            f"dbname={db_name} "
            f"sslmode={db_sslmode} "
            f"connect_timeout=10"
        )

        self.pool = ConnectionPool(
            conninfo=conninfo,
            min_size=2,
            max_size=10,
            open=True,
        )
        logger.info("Connected to CockroachDB via HAProxy at %s:%s", db_host, db_port)

    def close(self) -> None:
        """Close the connection pool."""
        if self.pool:
            self.pool.close()

    @contextmanager
    def get_connection(self):
        """Get a connection from the pool."""
        if self.pool is None:
            raise RuntimeError("Database pool not initialized. Call connect() first.")
        with self.pool.connection() as conn:
            yield conn

    @retry_on_serialization()
    def _transfer_funds_tx(
        self,
        conn: psycopg.Connection,
        from_id: uuid.UUID,
        to_id: uuid.UUID,
        amount: Decimal,
        idempotency_key: uuid.UUID,
    ) -> Dict[str, Any]:

    @retry_on_serialization()
    def create_account(self, conn: psycopg.Connection, owner_name: str, initial_balance: Decimal) -> uuid.UUID:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO accounts (owner_name, balance) VALUES (%s, %s) RETURNING account_id",
                (owner_name, initial_balance),
            )
            row = cur.fetchone()
            return row[0]

    @retry_on_serialization()
    def get_account(self, conn: psycopg.Connection, account_id: uuid.UUID) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT account_id, owner_name, balance FROM accounts WHERE account_id = %s",
                (account_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return {"account_id": row[0], "owner_name": row[1], "balance": row[2]}

    @retry_on_serialization()
    def transfer_funds(
        self,
        conn: psycopg.Connection,
        from_id: uuid.UUID,
        to_id: uuid.UUID,
        amount: Decimal,
        idempotency_key: uuid.UUID,
    ) -> Dict[str, Any]:
        """
        Execute an idempotent fund transfer inside a single transaction.

        Idempotency logic:
            1. Check if idempotency_key already exists in transactions table.
            2. If yes, return the cached result without mutating balances.
            3. If no, SELECT ... FOR UPDATE on source and destination accounts.
            4. Validate balances and account existence.
            5. Debit source, credit destination.
            6. Insert transaction record with the idempotency_key.
        """
        with conn.cursor() as cur:
            # --- 1. Idempotency check ---
            cur.execute(
                """
                SELECT transaction_id, from_account_id, to_account_id, amount, status, created_at
                FROM transactions
                WHERE idempotency_key = %s
                """,
                (idempotency_key,),
            )
            existing = cur.fetchone()
            if existing is not None:
                return {
                    "transaction_id": existing[0],
                    "idempotency_key": idempotency_key,
                    "from_account_id": existing[1],
                    "to_account_id": existing[2],
                    "amount": existing[3],
                    "status": existing[4],
                    "created_at": existing[5].isoformat() if existing[5] else None,
                    "idempotent_replay": True,
                }

            # --- 2. Lock source account ---
            cur.execute(
                "SELECT account_id, balance FROM accounts WHERE account_id = %s FOR UPDATE",
                (from_id,),
            )
            from_row = cur.fetchone()
            if from_row is None:
                raise ValueError(f"Source account {from_id} not found")
            from_balance = from_row[1]
            if from_balance < amount:
                raise ValueError(
                    f"Insufficient funds: available {from_balance}, requested {amount}"
                )

            # --- 3. Lock destination account ---
            cur.execute(
                "SELECT account_id FROM accounts WHERE account_id = %s FOR UPDATE",
                (to_id,),
            )
            to_row = cur.fetchone()
            if to_row is None:
                raise ValueError(f"Destination account {to_id} not found")

            # --- 4. Mutate balances ---
            cur.execute(
                "UPDATE accounts SET balance = balance - %s WHERE account_id = %s",
                (amount, from_id),
            )
            cur.execute(
                "UPDATE accounts SET balance = balance + %s WHERE account_id = %s",
                (amount, to_id),
            )

            # --- 5. Record transaction ---
            transaction_id = uuid.uuid4()
            cur.execute(
                """
                INSERT INTO transactions
                    (transaction_id, idempotency_key, from_account_id, to_account_id, amount, status)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING created_at
                """,
                (transaction_id, idempotency_key, from_id, to_id, amount, "completed"),
            )
            created_at_row = cur.fetchone()
            created_at = created_at_row[0] if created_at_row else None

            return {
                "transaction_id": transaction_id,
                "idempotency_key": idempotency_key,
                "from_account_id": from_id,
                "to_account_id": to_id,
                "amount": amount,
                "status": "completed",
                "created_at": created_at.isoformat() if created_at else None,
                "idempotent_replay": False,
            }

    @retry_on_serialization()
    def get_transactions(
        self, conn: psycopg.Connection, account_id: uuid.UUID
    ) -> list[Dict[str, Any]]:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT transaction_id, idempotency_key, from_account_id, to_account_id,
                       amount, status, created_at
                FROM transactions
                WHERE from_account_id = %s OR to_account_id = %s
                ORDER BY created_at DESC
                """,
                (account_id, account_id),
            )
            rows = cur.fetchall()
            return [
                {
                    "transaction_id": row[0],
                    "idempotency_key": row[1],
                    "from_account_id": row[2],
                    "to_account_id": row[3],
                    "amount": row[4],
                    "status": row[5],
                    "created_at": row[6].isoformat() if row[6] else None,
                }
                for row in rows
            ]


db = Database()
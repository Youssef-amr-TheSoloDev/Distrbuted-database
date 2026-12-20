"""
Load tester for the Distributed Simple Banking Transfer System.

Uses asyncio + httpx.AsyncClient to fire concurrent POST /transfers requests.
Generates random UUIDs for from_id, to_id, and idempotency_key on every request.

Usage (PowerShell):
    python load-tester\\load_test.py --url http://localhost:8000/transfers --concurrency 500 --requests 500
"""

import argparse
import asyncio
import random
import sys
import time
import uuid
from collections import Counter

import httpx


async def create_seed_accounts(
    client: httpx.AsyncClient, base_url: str, num_accounts: int = 10
) -> list[str]:
    """Create seed accounts for load testing via POST /accounts."""
    created: list[str] = []
    for i in range(num_accounts):
        try:
            resp = await client.post(
                f"{base_url}/accounts",
                json={
                    "owner_name": f"LoadTest User {i}",
                    "initial_balance": "10000.00",
                },
                timeout=10.0,
            )
            if resp.status_code == 201:
                data = resp.json()
                created.append(data["account_id"])
                print(f"  Created seed account {i + 1}/{num_accounts}: {data['account_id']}")
            else:
                print(f"  Warning: Failed to create seed account {i}: {resp.status_code}")
        except Exception as e:
            print(f"  Warning: Exception creating seed account {i}: {e}")
    return created


async def send_transfer(
    client: httpx.AsyncClient,
    base_url: str,
    from_id: str,
    to_id: str,
    amount: str,
    idem_key: str,
    semaphore: asyncio.Semaphore,
    stats: Counter,
    errors: list,
    lock: asyncio.Lock,
    request_idx: int,
) -> None:
    """Send a single transfer request under the concurrency semaphore."""
    async with semaphore:
        try:
            resp = await client.post(
                base_url,
                json={
                    "from_id": from_id,
                    "to_id": to_id,
                    "amount": amount,
                    "idempotency_key": idem_key,
                },
                timeout=15.0,
            )
            if resp.status_code == 200:
                stats["success"] += 1
            elif resp.status_code == 409:
                stats["insufficient_funds"] += 1
            elif resp.status_code == 429:
                stats["rate_limited"] += 1
            else:
                stats["errors"] += 1
                async with lock:
                    errors.append(f"Request {request_idx}: HTTP {resp.status_code} {resp.text[:200]}")
        except httpx.TimeoutException:
            stats["timeouts"] += 1
            async with lock:
                errors.append(f"Request {request_idx}: timeout")
        except Exception as exc:
            stats["exceptions"] += 1
            async with lock:
                errors.append(f"Request {request_idx}: {str(exc)[:200]}")


async def run_load_test(
    base_url: str,
    concurrency: int,
    total_requests: int,
    seed_accounts: bool = True,
) -> None:
    """Run the concurrent load test and print a summary."""
    print("=" * 60)
    print("Distributed Banking Transfer System - Async Load Tester")
    print("=" * 60)
    print(f"Target URL:      {base_url}")
    print(f"Concurrency:     {concurrency}")
    print(f"Total requests:  {total_requests}")
    print("=" * 60)

    stats: Counter = Counter()
    errors: list[str] = []
    lock = asyncio.Lock()
    semaphore = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient() as client:
        if seed_accounts:
            print("\nCreating seed accounts...")
            account_ids = await create_seed_accounts(client, base_url.rsplit("/", 1)[0])
            if len(account_ids) < 2:
                print("ERROR: Could not create enough seed accounts. Exiting.")
                sys.exit(1)
            print(f"Created {len(account_ids)} seed accounts.\n")
        else:
            account_ids = [str(uuid.uuid4()) for _ in range(10)]

        print(f"Starting concurrent load test ({concurrency} workers, {total_requests} transfers)...")
        start_time = time.perf_counter()

        tasks = []
        for i in range(total_requests):
            from_id = random.choice(account_ids)
            to_id = random.choice([a for a in account_ids if a != from_id])
            amount = f"{random.uniform(1.0, 100.0):.2f}"
            idem_key = str(uuid.uuid4())
            tasks.append(
                send_transfer(
                    client=client,
                    base_url=base_url,
                    from_id=from_id,
                    to_id=to_id,
                    amount=amount,
                    idem_key=idem_key,
                    semaphore=semaphore,
                    stats=stats,
                    errors=errors,
                    lock=lock,
                    request_idx=i,
                )
            )

        await asyncio.gather(*tasks)

    elapsed = time.perf_counter() - start_time

    print("\n" + "=" * 60)
    print("LOAD TEST RESULTS")
    print("=" * 60)
    print(f"Total transfers attempted: {total_requests}")
    print(f"Successful transfers:      {stats['success']}")
    print(f"Insufficient funds:        {stats['insufficient_funds']}")
    print(f"Rate limited:              {stats['rate_limited']}")
    print(f"Timeouts:                  {stats['timeouts']}")
    print(f"Exceptions:                {stats['exceptions']}")
    print(f"Other errors:              {stats['errors']}")
    print(f"Time elapsed:              {elapsed:.2f} seconds")
    if elapsed > 0:
        print(f"Throughput:                {total_requests / elapsed:.2f} transfers/sec")
    print("=" * 60)

    if errors:
        print(f"\nErrors ({len(errors)}):")
        for err in errors[:10]:
            print(f"  - {err}")
    print("=" * 60)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Async load tester for the Distributed Banking Transfer API"
    )
    parser.add_argument(
        "--url",
        default="http://localhost:8000/transfers",
        help="Target transfer endpoint URL",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=500,
        help="Maximum concurrent requests",
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=500,
        help="Total number of transfer requests to send",
    )
    parser.add_argument(
        "--no-seed",
        action="store_true",
        help="Skip creating seed accounts (use existing accounts)",
    )
    args = parser.parse_args()

    asyncio.run(
        run_load_test(
            base_url=args.url,
            concurrency=args.concurrency,
            total_requests=args.requests,
            seed_accounts=not args.no_seed,
        )
    )


if __name__ == "__main__":
    main()
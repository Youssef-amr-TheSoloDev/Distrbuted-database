"""
FastAPI application for the Distributed Simple Banking Transfer System.

Endpoints:
- POST /accounts          - Create a new bank account
- GET  /accounts/{id}     - Get account details and balance
- POST /transfers         - Transfer funds (idempotent)
- GET  /transactions/{id} - Get transaction history for an account
"""

import logging
from contextlib import asynccontextmanager
from decimal import Decimal
from uuid import UUID

from fastapi import FastAPI, HTTPException, status
from fastapi.responses import JSONResponse

from app.database import db
from app.models import (
    AccountCreate,
    AccountResponse,
    TransferCreate,
    TransferResponse,
    ErrorResponse,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("banking-api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: connect to DB on startup, close on shutdown."""
    logger.info("Starting up Banking API...")
    db.connect()
    yield
    logger.info("Shutting down Banking API...")
    db.close()


app = FastAPI(
    title="Distributed Simple Banking Transfer System",
    description="Backend REST API for bank accounts and fund transfers with CockroachDB",
    version="1.0.0",
    lifespan=lifespan,
)


@app.post(
    "/accounts",
    response_model=AccountResponse,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"model": ErrorResponse}},
    summary="Create a new bank account",
)
async def create_account(payload: AccountCreate):
    """Create a new bank account with the given owner name and initial balance."""
    try:
        with db.get_connection() as conn:
            account_id = db.create_account(
                conn,
                owner_name=payload.owner_name,
                initial_balance=payload.initial_balance,
            )
            account = db.get_account(conn, account_id)
    except Exception as e:
        logger.error("Failed to create account: %s", e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if account is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Account created but could not be retrieved",
        )
    return AccountResponse(**account)


@app.get(
    "/accounts/{account_id}",
    response_model=AccountResponse,
    responses={404: {"model": ErrorResponse}},
    summary="Get account details by ID",
)
async def get_account(account_id: UUID):
    """Retrieve account details and current balance."""
    with db.get_connection() as conn:
        account = db.get_account(conn, account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Account {account_id} not found",
        )
    return AccountResponse(**account)


@app.post(
    "/transfers",
    response_model=TransferResponse,
    status_code=status.HTTP_200_OK,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Transfer funds between accounts (idempotent)",
)
async def transfer_funds(payload: TransferCreate):
    """
    Initiate a fund transfer with idempotency.

    If the same idempotency_key is used again (e.g., after a network retry),
    the original transaction result is returned without deducting funds twice.
    """
    try:
        with db.get_connection() as conn:
            result = db.transfer_funds(
                conn,
                from_id=payload.from_id,
                to_id=payload.to_id,
                amount=payload.amount,
                idempotency_key=payload.idempotency_key,
            )
    except ValueError as e:
        error_msg = str(e)
        if "not found" in error_msg.lower():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=error_msg,
            )
        if "insufficient" in error_msg.lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=error_msg,
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_msg,
        )
    except Exception as e:
        logger.error("Transfer failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )

    return TransferResponse(**result)


@app.get(
    "/transactions/{account_id}",
    response_model=list[TransferResponse],
    responses={404: {"model": ErrorResponse}},
    summary="Get transaction history for an account",
)
async def get_transactions(account_id: UUID):
    """Retrieve transaction history (sent and received) for a specific account."""
    with db.get_connection() as conn:
        account = db.get_account(conn, account_id)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Account {account_id} not found",
        )
    with db.get_connection() as conn:
        transactions = db.get_transactions(conn, account_id)
    return [TransferResponse(**tx) for tx in transactions]


@app.get("/health", summary="Health check")
async def health_check():
    """Health check endpoint to verify the API is running."""
    return {"status": "healthy"}
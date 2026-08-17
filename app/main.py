import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import engine, Base, get_db
from app.schemas.rule import RuleCreate, RuleResponse
from app.schemas.stats import StatsResponse
from app.services.rule_service import create_rule
from app.services.webhook_service import process_webhook_event
from app.services.stats_service import get_stats
from app.utils.signature import verify_signature
from app.utils.logger import logger
from app.workers.outbox_worker import OutboxWorker
from app.workers.reconciler_worker import ReconcilerWorker

outbox_worker = OutboxWorker()
reconciler_worker = ReconcilerWorker()
worker_tasks = []

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize DB tables on startup
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    logger.log("info", "Starting background worker tasks")
    outbox_task = asyncio.create_task(outbox_worker.start())
    reconciler_task = asyncio.create_task(reconciler_worker.start())
    worker_tasks.extend([outbox_task, reconciler_task])

    yield

    logger.log("info", "Stopping background worker tasks")
    outbox_worker.stop()
    reconciler_worker.stop()
    for task in worker_tasks:
        task.cancel()

app = FastAPI(
    title="PseudoGram / LinkPlease Solution",
    version="1.0.0",
    lifespan=lifespan
)

@app.get("/")
async def root():
    return {
        "service": "LinkPlease Instagram DM Automation",
        "status": "online",
        "version": "1.0.0",
        "endpoints": {
            "health": "/health",
            "stats": "/stats",
            "rules": "/rules",
            "webhook": "/webhook",
            "docs": "/docs"
        }
    }

@app.get("/health")
async def health_check():
    return {"status": "ok"}

@app.post("/rules", response_model=RuleResponse, status_code=status.HTTP_201_CREATED)
async def handle_create_rule(
    rule_in: RuleCreate,
    db: AsyncSession = Depends(get_db)
):
    rule = await create_rule(db, rule_in)
    return RuleResponse(
        rule_id=rule.id,
        keyword=rule.keyword,
        dm_message=rule.dm_message
    )

@app.post("/webhook")
async def handle_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    raw_body = await request.body()
    sig_header = request.headers.get("X-PseudoGram-Signature")

    # Signature verification
    if settings.PSEUDOGRAM_API_KEY and settings.PSEUDOGRAM_API_KEY != "test_api_key":
        if not verify_signature(raw_body, sig_header, settings.PSEUDOGRAM_API_KEY):
            logger.log("warning", "Unauthorized webhook signature")
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")
    elif sig_header:
        # If signature header provided even with default test key, verify
        if not verify_signature(raw_body, sig_header, settings.PSEUDOGRAM_API_KEY):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload")

    success, message = await process_webhook_event(db, payload)
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "accepted", "detail": message})

@app.get("/stats", response_model=StatsResponse)
async def handle_get_stats(
    db: AsyncSession = Depends(get_db)
):
    return await get_stats(db)

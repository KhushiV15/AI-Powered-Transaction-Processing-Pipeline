from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.database import Base, engine
from app.routers import jobs


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="AI-Powered Transaction Processing Pipeline",
    description="Async CSV ingestion, LLM classification, anomaly detection, and narrative summaries.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(jobs.router)


@app.get("/health")
def health():
    return {"status": "ok"}

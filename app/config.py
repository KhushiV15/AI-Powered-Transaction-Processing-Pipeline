from pydantic_settings import BaseSettings
from typing import Set


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql://postgres:postgres@db:5432/transactions_db"
    REDIS_URL: str = "redis://redis:6379/0"
    GEMINI_API_KEY: str = ""
    LLM_BATCH_SIZE: int = 20
    UPLOAD_DIR: str = "/data/uploads"
    DOMESTIC_BRANDS: Set[str] = {
        "Swiggy", "Zomato", "Ola", "IRCTC",
        "Flipkart", "Jio Recharge", "HDFC ATM", "BookMyShow",
    }

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
import httpx

from app.db.session import async_session_maker
from app.services.parser import parse_and_store

router = APIRouter(prefix="/parse", tags=["parser"])


async def get_session() -> AsyncSession:
    async with async_session_maker() as session:
        yield session


# @router.post("/")
# async def parse_endpoint(session: AsyncSession = Depends(get_session)) -> dict:
#     created_count = await parse_and_store(session)
#     return {"created": created_count}

 
@router.post("/")
async def parse_endpoint(session: AsyncSession = Depends(get_session)) -> dict:
    try:
        created_count = await parse_and_store(session)
        return {"created": created_count}
    except httpx.HTTPError as exc:
        message = str(exc)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch data: {message}",
        ) from exc
from __future__ import annotations

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.config import settings


def queue_settings() -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_dsn)


async def get_queue() -> ArqRedis:
    return await create_pool(queue_settings())

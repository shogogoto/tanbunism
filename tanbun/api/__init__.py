"""root api."""

from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from neomodel import adb

from tanbun.api.middleware.error_handling import ErrorHandlingMiddleware
from tanbun.api.middleware.logging import LoggingMiddleware
from tanbun.api.middleware.logging.log_config import setup_logging
from tanbun.api.middleware.transaction import Neo4jTransactionMiddleware
from tanbun.config.env import Settings
from tanbun.feature.achievement.router.router import user_achievement_router
from tanbun.feature.admin import admin_router
from tanbun.feature.article.router import router as article_router
from tanbun.feature.bookmark.router import router as bookmark_router
from tanbun.feature.clipping.router import router as clipping_router
from tanbun.feature.dashboard import dashboard_router
from tanbun.feature.domain.types import UUIDy
from tanbun.feature.entry.router import entry_router
from tanbun.feature.game.economy import grant_review_reward
from tanbun.feature.game.router import router as game_router
from tanbun.feature.gamification import gamification_router
from tanbun.feature.language_service.router import language_router
from tanbun.feature.media import worker as media_worker
from tanbun.feature.notification import notification_router
from tanbun.feature.quiz.router.router import quiz_router
from tanbun.feature.recommendation.pagerank.router import router as pagerank_router
from tanbun.feature.recommendation.pagerank.worker import start_worker, stop_worker
from tanbun.feature.recommendation.router import router as review_settings_router
from tanbun.feature.reconstruction.router import router as reconstruction_router
from tanbun.feature.tanbun.router import tanbun_router
from tanbun.feature.user import PREFIX_USER
from tanbun.feature.user.routers import auth_router, user_router
from tanbun.feature.user.routers.images import router as media_router

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator


s = Settings()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator:
    """Set up DB etc."""
    s.setup_db()
    worker = start_worker()
    image_worker = media_worker.start_worker()
    try:
        yield
    finally:
        await media_worker.stop_worker(image_worker)
        await stop_worker(worker)
        await adb.close_connection()


class CorsFastAPI(FastAPI):
    """ServerErrorMiddlewareの500応答も含め、全応答へCORSを付ける."""

    def build_middleware_stack(self):
        """FastAPIの例外処理も外側のCORSで包む."""
        return CORSMiddleware(
            super().build_middleware_stack(),
            allow_credentials=True,
            allow_origins=s.allow_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )


api = CorsFastAPI(lifespan=lifespan)


async def _grant_quiz_review_reward(user_id: UUIDy) -> bool:
    """復習回答の保存後にゲーム報酬を判定する."""
    _state, awarded = await grant_review_reward(user_id, quiz=True)
    return awarded


api.state.quiz_review_reward = _grant_quiz_review_reward
api.add_middleware(ErrorHandlingMiddleware)
api.add_middleware(
    Neo4jTransactionMiddleware,
    # paths=["/api/v1"], 適用パス
)
api.add_middleware(LoggingMiddleware)

api.include_router(auth_router())
api.include_router(media_router)
api.include_router(user_router())
api.include_router(admin_router())
api.include_router(
    user_achievement_router(),
    prefix=PREFIX_USER,
    tags=["public_user"],
)
api.include_router(entry_router())
api.include_router(dashboard_router())
api.include_router(gamification_router())
api.include_router(game_router)
api.include_router(review_settings_router)
api.include_router(pagerank_router)
api.include_router(language_router())
api.include_router(notification_router())
api.include_router(bookmark_router)
api.include_router(article_router)
api.include_router(clipping_router)
api.include_router(reconstruction_router)
api.include_router(tanbun_router(), prefix="/tanbun", tags=["tanbun"])
api.include_router(quiz_router())


def is_pytest_running() -> bool:  # noqa: D103
    return "pytest" in sys.modules


if not is_pytest_running():
    setup_logging()


def root_router() -> FastAPI:  # noqa: D103
    return api


@api.get("/health")
async def check_health() -> str:  # noqa: RUF029
    """Check health."""
    return "ok"

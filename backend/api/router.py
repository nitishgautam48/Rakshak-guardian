"""Aggregates all routers into the public API."""

from fastapi import APIRouter

from backend.routers import (
    admin,
    analyze,
    auth,
    channels,
    chat,
    dashboard,
    family,
    incidents,
    mock,
    scan,
    system,
    voice,
)

api_router = APIRouter()
for module in (system, auth, scan, analyze, channels, chat, voice, dashboard, family, incidents, mock, admin):
    api_router.include_router(module.router)

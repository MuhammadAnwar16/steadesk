"""Health check and OS permission status for the desktop app."""

from __future__ import annotations

import sys

from fastapi import APIRouter, HTTPException

from steadesk.platform import permissions

router = APIRouter()

VERSION = "0.2.0"


@router.get("/api/health")
async def health():
    return {"status": "ok", "version": VERSION, "platform": sys.platform}


@router.get("/api/system/permissions")
async def list_permissions():
    return {"platform": sys.platform, "permissions": [p.to_dict() for p in permissions.status()]}


@router.post("/api/system/permissions/{permission_id}/request", status_code=204)
async def request_permission(permission_id: str):
    if not permissions.request(permission_id):
        raise HTTPException(status_code=404, detail=f"Unknown permission '{permission_id}'")

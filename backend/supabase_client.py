"""Lightweight async Supabase PostgREST + RPC client using httpx."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import HTTPException


class SupabaseClient:
    def __init__(self, supabase_url: str, service_role_key: str) -> None:
        self.base_url = f"{supabase_url.rstrip('/')}/rest/v1"
        headers = {
            "apikey": service_role_key,
            "Content-Type": "application/json",
        }
        # New Supabase secret keys (sb_secret_...) are NOT JWTs and must be sent
        # via the `apikey` header only; legacy JWT service_role keys use Bearer too.
        if not service_role_key.startswith("sb_"):
            headers["Authorization"] = f"Bearer {service_role_key}"
        self.headers = headers
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=self.headers,
            timeout=30.0,
        )

    async def close(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _handle_error(resp: httpx.Response) -> None:
        if resp.is_success:
            return
        try:
            detail = resp.json()
            msg = detail.get("message") or detail.get("details") or str(detail)
        except Exception:
            msg = resp.text or f"Database HTTP {resp.status_code}"
        if resp.status_code == 409:
            raise HTTPException(status_code=409, detail=f"ข้อมูลซ้ำในระบบ: {msg}")
        raise HTTPException(status_code=502, detail=f"เชื่อมต่อฐานข้อมูลไม่สำเร็จ: {msg}")

    async def select(
        self,
        table: str,
        *,
        select: str = "*",
        filters: dict[str, str] | None = None,
        order: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {"select": select}
        if filters:
            params.update(filters)
        if order:
            params["order"] = order
        if limit is not None:
            params["limit"] = str(limit)
        resp = await self._client.get(f"/{table}", params=params)
        self._handle_error(resp)
        return resp.json()

    async def insert(
        self,
        table: str,
        payload: dict[str, Any] | list[dict[str, Any]],
        *,
        returning: bool = True,
    ) -> list[dict[str, Any]]:
        prefer = "return=representation" if returning else "return=minimal"
        resp = await self._client.post(
            f"/{table}",
            headers={"Prefer": prefer},
            json=payload,
        )
        self._handle_error(resp)
        return resp.json() if returning and resp.content else []

    async def upsert(
        self,
        table: str,
        payload: dict[str, Any] | list[dict[str, Any]],
        *,
        on_conflict: str,
        returning: bool = False,
    ) -> list[dict[str, Any]]:
        prefer = (
            "resolution=merge-duplicates,return=representation"
            if returning
            else "resolution=merge-duplicates,return=minimal"
        )
        resp = await self._client.post(
            f"/{table}",
            params={"on_conflict": on_conflict},
            headers={"Prefer": prefer},
            json=payload,
        )
        self._handle_error(resp)
        return resp.json() if returning and resp.content else []

    async def update(
        self,
        table: str,
        filters: dict[str, str],
        payload: dict[str, Any],
        *,
        returning: bool = True,
    ) -> list[dict[str, Any]]:
        prefer = "return=representation" if returning else "return=minimal"
        resp = await self._client.patch(
            f"/{table}",
            params=filters,
            headers={"Prefer": prefer},
            json=payload,
        )
        self._handle_error(resp)
        return resp.json() if returning and resp.content else []

    async def delete(self, table: str, filters: dict[str, str]) -> None:
        resp = await self._client.delete(
            f"/{table}",
            params=filters,
            headers={"Prefer": "return=minimal"},
        )
        self._handle_error(resp)

    async def rpc(self, fn_name: str, params: dict[str, Any] | None = None) -> Any:
        resp = await self._client.post(f"/rpc/{fn_name}", json=params or {})
        self._handle_error(resp)
        return resp.json()

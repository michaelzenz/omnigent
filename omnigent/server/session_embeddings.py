"""Optional similarity scores for the owner's recent sessions."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import math
import re
import struct
from collections.abc import Mapping, Sequence
from typing import Any

import httpx


class EmbeddingUnavailable(Exception):
    pass


def pack_vector(values: Sequence[float]) -> str:
    if not 1 <= len(values) <= 3072:
        raise ValueError("Expected between 1 and 3072 dimensions")
    norm = math.hypot(*values)
    if not math.isfinite(norm) or not norm:
        raise ValueError("Expected a finite nonzero vector")
    data = struct.pack(f"<{len(values)}f", *(value / norm for value in values))
    return base64.b64encode(data).decode("ascii")


def unpack_vector(packed: str) -> tuple[float, ...]:
    data = base64.b64decode(packed, validate=True)
    return struct.unpack(f"<{len(data) // 4}f", data)


class SessionEmbeddings:
    def __init__(self, endpoint: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", endpoint):
            raise ValueError("Invalid session embedding endpoint name")
        self.endpoint = endpoint
        self._slots = asyncio.Semaphore(4)

    async def embed(self, text: str) -> str:
        def credentials() -> tuple[str, dict[str, str]]:
            from databricks.sdk.core import Config

            config = Config()
            if not config.host:
                raise ValueError("Configure a workspace for session discovery")
            return config.host.rstrip("/"), dict(config.authenticate())

        async with self._slots, asyncio.timeout(10):
            host, headers = await asyncio.to_thread(credentials)
            url = f"{host}/serving-endpoints/{self.endpoint}/invocations"
            async with httpx.AsyncClient(timeout=8) as client:
                response = await client.post(url, json={"input": [text]}, headers=headers)
                response.raise_for_status()
            return pack_vector(response.json()["data"][0]["embedding"])

    async def index(self, text: str, previous: Mapping[str, Any]) -> dict[str, str]:
        digest = hashlib.sha256(text.encode()).hexdigest()
        if previous.get("endpoint") == self.endpoint and previous.get("digest") == digest:
            vector = previous["vector"]
        else:
            vector = await self.embed(text)
        return {"vector": vector, "digest": digest, "endpoint": self.endpoint}

    async def scores(
        self, query: str, records: Mapping[str, dict[str, Any]]
    ) -> dict[str, float]:
        eligible = {
            key: record["vector"]
            for key, record in records.items()
            if record.get("endpoint") == self.endpoint and record.get("vector")
        }
        if not eligible:
            return {}
        try:
            target = unpack_vector(await self.embed(query))
        except Exception as exc:
            raise EmbeddingUnavailable from exc
        scores = {}
        for key, packed in eligible.items():
            values = unpack_vector(packed)
            if len(values) == len(target):
                scores[key] = sum(a * b for a, b in zip(values, target, strict=True))
        return scores

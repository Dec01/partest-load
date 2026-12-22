"""Injected partest TokenManager authenticates requests without entering snapshots."""

from __future__ import annotations

import asyncio

import httpx

from partest_load.configs.endpoints import EndpointConfig
from partest_load.core.client import make_single_request


class _Tokens:
    def __init__(self):
        self.roles = []

    async def get_access_token(self, *, role=None):
        self.roles.append(role)
        return "cached-test-token"


def test_token_manager_supplies_bearer_auth_and_stays_out_of_snapshots():
    tokens = _Tokens()
    endpoint = EndpointConfig(
        name="x",
        base_url="https://service.invalid",
        path="/x",
        method="GET",
        headers={"X-Request-ID": "request-1"},
        token_manager=tokens,
        token_role="reader",
    )
    seen = []

    def handler(request):
        seen.append(request.headers)
        return httpx.Response(200)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await make_single_request(client, endpoint)

    result = asyncio.run(run())

    assert result["success"] is True
    assert seen[0]["Authorization"] == "Bearer cached-test-token"
    assert seen[0]["X-Request-ID"] == "request-1"
    assert tokens.roles == ["reader"]
    assert "token_manager" not in endpoint.snapshot()
    assert "token_manager" not in endpoint.model_dump()
    assert "cached-test-token" not in repr(endpoint.snapshot())

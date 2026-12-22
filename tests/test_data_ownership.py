"""Declared write profiles must make their data safe for consumer-side cleanup."""

from __future__ import annotations

import pytest

from partest.data_marker import TEST_MARKER
from partest_load.configs.endpoints import EndpointConfig


def test_every_created_variant_must_carry_the_family_test_marker():
    with pytest.raises(ValueError, match="вариант 2"):
        EndpointConfig(
            name="x",
            base_url="https://service.invalid",
            path="/x",
            method="POST",
            creates_data=True,
            payloads=[
                {"body": {"name": f"{TEST_MARKER} first"}},
                {"body": {"name": "unmarked"}},
            ],
        )


def test_nested_marker_is_accepted_without_changing_the_payload():
    body = {"nested": {"name": f"{TEST_MARKER} created"}}
    endpoint = EndpointConfig(
        name="x",
        base_url="https://service.invalid",
        path="/x",
        method="POST",
        creates_data=True,
        payloads=[{"body": body}],
    )
    assert endpoint.payloads[0].body == body

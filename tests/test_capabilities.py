from __future__ import annotations

import pytest

from pyrepnix.core.capabilities import (
    CATEGORY_CAPABILITIES,
    capabilities_for_category,
    capabilities_for_provider,
)
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.evidence import CoverageEvidence
from pyrepnix.core.models import HealthResult
from pyrepnix.providers.catalog import PROVIDERS
from pyrepnix.providers.imports import ISOLATED_IMPORTS


def test_capability_registry_covers_all_categories_and_providers():
    assert set(CATEGORY_CAPABILITIES) == set(CATEGORY_IDS)
    assert all(capabilities_for_category(category) for category in CATEGORY_IDS)
    ids = [capability.id for capabilities in CATEGORY_CAPABILITIES.values() for capability in capabilities]
    assert len(ids) == len(set(ids))
    for provider in (*PROVIDERS, ISOLATED_IMPORTS):
        assert {capability.category for capability in capabilities_for_provider(provider.id)} == set(
            provider.categories
        )
    assert capabilities_for_provider("unknown") == ()


def test_coverage_evidence_distinguishes_unknown_from_empty_and_serializes_scope():
    unknown = CoverageEvidence("mypy", "types", "packages/a", True, False, reason="File inventory unavailable")
    empty = CoverageEvidence("mypy", "types", "packages/b", False, False, (), ("excluded.py",), "No files selected")
    result = HealthResult("mypy", "Mypy", "types", "pass", coverage_evidence=[unknown, empty])
    assert result.to_dict()["coverageEvidence"] == [
        {
            "provider": "mypy",
            "category": "types",
            "scope": "packages/a",
            "executed": True,
            "verified": False,
            "filesChecked": None,
            "filesExcluded": [],
            "reason": "File inventory unavailable",
        },
        {
            "provider": "mypy",
            "category": "types",
            "scope": "packages/b",
            "executed": False,
            "verified": False,
            "filesChecked": [],
            "filesExcluded": ["excluded.py"],
            "reason": "No files selected",
        },
    ]
    with pytest.raises(ValueError, match="requires execution"):
        CoverageEvidence("mypy", "types", ".", False, True)

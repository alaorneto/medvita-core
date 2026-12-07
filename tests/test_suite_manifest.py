"""Suite descriptor (suite.json) and v3 release catalog checks.

No database: validates suite.json against the four app manifests, tools/check_package.py,
and the core's signed v3 catalog format.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from skeleton.system import packages

ROOT = Path(__file__).resolve().parents[1]
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
SUITE_FIELDS = {"suite_id", "name", "description", "members"}


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _dummy_entry(manifest: dict, *, channel: str = "stable") -> dict:
    digest = hashlib.sha256(manifest["app_id"].encode("utf-8")).hexdigest()
    return {
        "component_id": manifest["app_id"],
        "kind": "app",
        "version": manifest["version"],
        "channel": channel,
        "compatibility": manifest["compatibility"],
        "artifact": f"v{manifest['version']}/{manifest['package_name']}-{manifest['version']}.skapp",
        "digest": digest,
        "signature": base64.b64encode(b"\x00" * 64).decode("ascii"),
        "publisher": manifest["publisher"],
        "notes": "",
        "migrations": manifest["migrations"],
        "dependencies": manifest["dependencies"],
        "conflicts": manifest.get("conflicts", {}),
    }


def test_suite_json_matches_the_four_apps_and_core_contract():
    suite_path = ROOT / "suite.json"
    assert suite_path.is_file(), "suite.json missing at repository root"
    suite = _load_json(suite_path)
    assert set(suite) == SUITE_FIELDS
    assert suite["suite_id"] == "io.medvita.core"
    assert packages.STABLE_ID.fullmatch(suite["suite_id"])
    assert isinstance(suite["name"], str) and 1 <= len(suite["name"]) <= 200
    assert isinstance(suite["description"], str) and 1 <= len(suite["description"]) <= 2000

    manifests = [_load_json(ROOT / app / "manifest.json") for app in APPS]
    expected_members = [item["app_id"] for item in manifests]
    assert suite["members"] == expected_members
    assert suite["suite_id"] not in set(expected_members) | {"django-skeleton"}


def test_suite_builds_and_validates_as_signed_v3_catalog(tmp_path):
    suite = _load_json(ROOT / "suite.json")
    manifests = [_load_json(ROOT / app / "manifest.json") for app in APPS]
    version = manifests[0]["version"]

    private_key = tmp_path / "publisher.pem"
    public_key = tmp_path / "publisher.pub.pem"
    packages.initialize_keys(private_key, public_key)
    trust_store = {"katua-tech": public_key}

    entries = [_dummy_entry(item) for item in manifests]
    suite_entry = {
        "suite_id": suite["suite_id"],
        "version": version,
        "channel": "stable",
        "name": suite["name"],
        "description": suite["description"],
        "notes": "",
        "members": {member: version for member in suite["members"]},
    }
    output = tmp_path / "skeleton-index.json"
    expires_at = (datetime.now(UTC) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    packages.build_catalog(
        entries,
        output,
        private_key,
        publisher="katua-tech",
        generation=1,
        expires_at=expires_at,
        suites=[suite_entry],
    )

    envelope = _load_json(output)
    assert envelope["catalog"]["catalog_version"] == 3
    validated = packages.validate_catalog(envelope, trust_store, channels=("stable",))
    assert len(validated["entries"]) == 4
    assert validated["suites"] == [suite_entry]

    # Tampering with any suite member must invalidate the catalog signature.
    tampered = json.loads(json.dumps(envelope))
    tampered["catalog"]["suites"][0]["members"].pop("io.medvita.finance")
    with pytest.raises(packages.PackageError):
        packages.validate_catalog(tampered, trust_store, channels=("stable",))


def test_check_package_rejects_suite_json():
    tools_dir = str(ROOT / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import check_package

    clean = check_package.problems(["LICENSE", "manifest.json", "apps.py"], "med_patients")
    assert clean == []

    at_root = check_package.problems(["LICENSE", "suite.json"], "med_patients")
    assert any("suite.json" in item for item in at_root)

    nested = check_package.problems(["LICENSE", "med_patients/suite.json"], "med_patients")
    assert any("suite.json" in item for item in nested)


def test_core_ref_matches_manifests_and_theme():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    publish = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    ci_ref = re.search(r"^\s*SKELETON_REF:\s*(\S+)", ci, re.M).group(1)
    publish_ref = re.search(r"^\s*SKELETON_REF:\s*(\S+)", publish, re.M).group(1)
    assert ci_ref == publish_ref

    # The 0.8 line is the bridge for instances on core 0.19 (#267): their agent climbs one minor line at a
    # time, so the apps accept 0.19 (the core of this line), 0.20 and 0.21 (the core of 0.9.0), never 0.22.
    major, minor, _ = (int(part) for part in ci_ref.lstrip("v").split("."))
    expected_range = f">={major}.{minor}.0,<{major}.{minor + 3}.0"
    assert expected_range == ">=0.19.0,<0.22.0"

    for app in APPS:
        data = _load_json(ROOT / app / "manifest.json")
        assert data["compatibility"]["skeleton"] == expected_range, app
        for dep, spec in data["dependencies"].items():
            if dep.startswith("org.skeleton."):
                assert spec == expected_range, (app, dep)

    theme = _load_json(ROOT / "med_patients" / "themes" / "medvita" / "theme.json")
    assert theme["compatibility"]["skeleton"] == expected_range

    example = _load_json(ROOT / "tests" / "apps" / "med_example" / "manifest.json")
    assert example["compatibility"]["skeleton"] == expected_range

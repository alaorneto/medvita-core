"""Suite manifest (suite.json), its signed v4 catalog component and the v3 transition.

No database: validates suite.json against the four app manifests with the core's suite manifest
rules, the format 4 catalog that `package build-suite` + `index` publish (skeleton#1148),
tools/drop_legacy_suites.py, tools/check_package.py and the pinned core reference.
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
# The day's work first: the order of the apps in the left rail, the home and the settings menu.
MENU_ORDER = ("med_scheduling", "med_patients", "med_records", "med_finance")
TOOLS = str(ROOT / "tools")
PUBLISHER = "katua-tech"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tool(name: str):
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    return __import__(name)


def _core_range() -> str:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    ref = re.search(r"^\s*SKELETON_REF:\s*(\S+)", ci, re.M).group(1)
    major, minor, _ = (int(part) for part in ref.lstrip("v").split("."))
    return f">={major}.{minor}.0,<{major}.{minor + 1}.0"


def _expires_at() -> str:
    return (datetime.now(UTC) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _signature() -> str:
    return base64.b64encode(b"\x00" * 64).decode("ascii")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _dummy_entry(manifest: dict, *, channel: str = "stable") -> dict:
    return {
        "component_id": manifest["app_id"],
        "kind": "app",
        "version": manifest["version"],
        "channel": channel,
        "compatibility": manifest["compatibility"],
        "artifact": f"v{manifest['version']}/{manifest['app_id']}-{manifest['version']}.skapp",
        "digest": _digest(manifest["app_id"]),
        "signature": _signature(),
        "publisher": manifest["publisher"],
        "notes": "",
        "migrations": manifest["migrations"],
        "dependencies": manifest["dependencies"],
        "conflicts": manifest.get("conflicts", {}),
    }


def _signed_suite(suite: dict, entries: list[dict], *, channel: str = "stable") -> dict:
    """The suite component `index` writes for a `.sksuite` built by `package build-suite`."""
    version = suite["version"]
    return {
        "suite_id": suite["suite_id"],
        "kind": "suite",
        "version": version,
        "channel": channel,
        "name": suite["name"],
        "description": suite["description"],
        "notes": "",
        "compatibility": suite["compatibility"],
        "artifact": f"v{version}/{suite['suite_id']}-{version}.sksuite",
        "digest": _digest(suite["suite_id"]),
        "signature": _signature(),
        "publisher": suite["publisher"],
        "dependencies": suite["dependencies"],
        "conflicts": suite["conflicts"],
        "members": {
            entry["component_id"]: {"version": version, "digest": entry["digest"], "optional": False}
            for entry in entries
        },
    }


def _keys(tmp_path: Path) -> tuple[Path, Path, Path]:
    private_key = tmp_path / "publisher.pem"
    public_key = tmp_path / "publisher.pub.pem"
    packages.initialize_keys(private_key, public_key)
    trust_store = tmp_path / "trust.json"
    trust_store.write_text(json.dumps({PUBLISHER: public_key.name}), encoding="utf-8")
    return private_key, public_key, trust_store


def test_suite_json_is_a_valid_suite_manifest_of_the_four_apps():
    suite = _load_json(ROOT / "suite.json")
    canonical = packages.validate_suite_manifest(suite)  # refuses unknown fields and the v3 format
    assert {key: value for key, value in canonical.items() if key != "compatibility"} == {
        key: value for key, value in suite.items() if key != "compatibility"
    }
    assert suite["kind"] == "suite"
    assert suite["suite_id"] == "io.medvita.core"
    assert suite["documentation_root"] == "docs"
    assert suite["compatibility"]["skeleton"] == _core_range()

    manifests = [_load_json(ROOT / app / "manifest.json") for app in APPS]
    # The core lists a suite's apps in the order of its members, in the menu and on the home (#312).
    by_label = {item["app_label"]: item["app_id"] for item in manifests}
    assert suite["members"] == {"required": [by_label[app] for app in MENU_ORDER], "optional": []}
    for manifest in manifests:
        app_id = manifest["app_id"]
        assert manifest["suite"] == suite["suite_id"], app_id
        assert manifest["version"] == suite["version"], app_id
        assert manifest["publisher"] == suite["publisher"], app_id
        assert manifest["compatibility"]["skeleton"] == suite["compatibility"]["skeleton"], app_id
    assert suite["suite_id"] not in {item["app_id"] for item in manifests} | {"django-skeleton"}


def test_suite_publishes_as_signed_component_of_a_v4_catalog(tmp_path):
    suite = _load_json(ROOT / "suite.json")
    manifests = [_load_json(ROOT / app / "manifest.json") for app in APPS]
    private_key, _, trust_store_path = _keys(tmp_path)
    trust_store = packages.load_trust_store(trust_store_path)

    entries = [_dummy_entry(item) for item in manifests]
    component = _signed_suite(suite, entries)
    output = tmp_path / "skeleton-index.json"
    packages.build_catalog(
        entries,
        output,
        private_key,
        publisher=PUBLISHER,
        generation=1,
        expires_at=_expires_at(),
        suites=[component],
    )

    envelope = _load_json(output)
    assert envelope["catalog"]["catalog_version"] == 4
    validated = packages.validate_catalog(envelope, trust_store, channels=("stable",))
    assert len(validated["entries"]) == 4
    assert validated["suites"] == [component]

    # Tampering with a member digest must invalidate the catalog signature.
    tampered = json.loads(json.dumps(envelope))
    tampered["catalog"]["suites"][0]["members"]["io.medvita.finance"]["digest"] = _digest("other")
    with pytest.raises(packages.PackageError):
        packages.validate_catalog(tampered, trust_store, channels=("stable",))


def test_signed_suite_cannot_sit_beside_a_v3_suite(tmp_path):
    suite = _load_json(ROOT / "suite.json")
    manifests = [_load_json(ROOT / app / "manifest.json") for app in APPS]
    private_key, _, _ = _keys(tmp_path)
    entries = [_dummy_entry(item) for item in manifests]
    legacy = {
        "suite_id": suite["suite_id"],
        "version": suite["version"],
        "channel": "stable",
        "name": suite["name"],
        "description": suite["description"],
        "notes": "",
        "members": {item["app_id"]: suite["version"] for item in manifests},
    }
    with pytest.raises(packages.PackageError):
        packages.build_catalog(
            entries,
            tmp_path / "mixed.json",
            private_key,
            publisher=PUBLISHER,
            generation=1,
            expires_at=_expires_at(),
            suites=[legacy, _signed_suite(suite, entries)],
        )


def _v3_catalog(tmp_path: Path, private_key: Path) -> Path:
    """A previous index as v0.3-v0.8 published it: apps plus a format 3 suite."""
    entries, legacy = [], []
    for version in ("0.7.0", "0.8.0"):
        members = {}
        for app in APPS:
            manifest = _load_json(ROOT / app / "manifest.json") | {"version": version}
            entries.append(_dummy_entry(manifest))
            members[manifest["app_id"]] = version
        legacy.append(
            {
                "suite_id": "io.medvita.core",
                "version": version,
                "channel": "stable",
                "name": "Medvita Core",
                "description": "Suíte",
                "notes": "",
                "members": members,
            }
        )
    output = tmp_path / "previous.json"
    packages.build_catalog(
        entries,
        output,
        private_key,
        publisher=PUBLISHER,
        generation=7,
        expires_at=_expires_at(),
        suites=legacy,
    )
    assert _load_json(output)["catalog"]["catalog_version"] == 3
    return output


def test_drop_legacy_suites_resigns_the_previous_index_without_v3_suites(tmp_path, capsys):
    drop_legacy_suites = _tool("drop_legacy_suites")
    private_key, _, trust_store = _keys(tmp_path)
    previous = _v3_catalog(tmp_path, private_key)
    output = tmp_path / "transition.json"
    args = ["--trust-store", str(trust_store), "--private-key", str(private_key), "--expires-at", _expires_at()]

    assert drop_legacy_suites.main([str(previous), "--output", str(output), *args]) == 0
    assert "io.medvita.core 0.8.0 (stable)" in capsys.readouterr().out

    before = _load_json(previous)["catalog"]
    after = packages.validate_catalog(_load_json(output), packages.load_trust_store(trust_store))
    assert after["entries"] == before["entries"]
    assert after["suites"] == []
    assert after["generation"] == before["generation"] + 1

    # Without format 3 suites there is nothing to drop and nothing is written.
    again = tmp_path / "again.json"
    assert drop_legacy_suites.main([str(output), "--output", str(again), *args]) == 0
    assert "nada a retirar" in capsys.readouterr().out
    assert not again.exists()


def test_drop_legacy_suites_signed_returns_the_index_to_format_2(tmp_path, capsys):
    """#268: agents before 0.21.0 read formats 1 to 3 only, so the publication can drop the .sksuite."""
    drop_legacy_suites = _tool("drop_legacy_suites")
    suite = _load_json(ROOT / "suite.json")
    manifests = [_load_json(ROOT / app / "manifest.json") for app in APPS]
    private_key, _, trust_store = _keys(tmp_path)
    entries = [_dummy_entry(item) for item in manifests]
    previous = tmp_path / "previous.json"
    packages.build_catalog(
        entries,
        previous,
        private_key,
        publisher=PUBLISHER,
        generation=3,
        expires_at=_expires_at(),
        suites=[_signed_suite(suite, entries)],
    )
    args = ["--trust-store", str(trust_store), "--private-key", str(private_key), "--expires-at", _expires_at()]

    # Without --signed, a signed suite stays: nothing is written.
    kept = tmp_path / "kept.json"
    assert drop_legacy_suites.main([str(previous), "--output", str(kept), *args]) == 0
    assert "nada a retirar" in capsys.readouterr().out
    assert not kept.exists()

    output = tmp_path / "apps.json"
    assert drop_legacy_suites.main([str(previous), "--output", str(output), "--signed", *args]) == 0
    assert f"io.medvita.core {suite['version']} (stable)" in capsys.readouterr().out
    envelope = _load_json(output)
    assert envelope["catalog"]["catalog_version"] == 2
    after = packages.validate_catalog(envelope, packages.load_trust_store(trust_store))
    assert after["entries"] == _load_json(previous)["catalog"]["entries"]
    assert after["suites"] == []
    assert after["generation"] == 4

    # An index without suites has nothing to drop, even with --signed.
    again = tmp_path / "again.json"
    assert drop_legacy_suites.main([str(output), "--output", str(again), "--signed", *args]) == 0
    assert "nada a retirar" in capsys.readouterr().out
    assert not again.exists()


def test_check_package_rejects_suite_json():
    check_package = _tool("check_package")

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

    expected_range = _core_range()
    assert _load_json(ROOT / "suite.json")["compatibility"]["skeleton"] == expected_range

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

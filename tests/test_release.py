from __future__ import annotations

import importlib.util
import json
import tomllib
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parents[1]


def load_release() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release", ROOT / "scripts" / "release.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = load_release()
MANIFEST = json.dumps({"domain": "biblo", "requirements": ["biblo==0.3.0"], "version": "0.3.0"})


def test_a_release_bumps_the_integration_and_its_pin() -> None:
    manifest = json.loads(release.release_manifest(MANIFEST, "0.4.0"))

    assert manifest == {"domain": "biblo", "requirements": ["biblo==0.4.0"], "version": "0.4.0"}


def test_a_manifest_out_of_step_is_reported() -> None:
    assert release.manifest_problems(MANIFEST, "0.3.0") == []
    assert release.manifest_problems(MANIFEST, "0.4.0") == [
        "manifest.json's version is 0.3.0, not 0.4.0",
        "manifest.json does not require biblo==0.4.0",
    ]


def test_the_integration_ships_with_this_version_of_the_library() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]

    assert release.manifest_problems(release.MANIFEST.read_text(), version) == []

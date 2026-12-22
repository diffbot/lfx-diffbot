import json
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from lfx.extension import validate_extension

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "src" / "lfx_diffbot"


def _pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def test_validate_ok():
    result = validate_extension(PKG)
    assert result.ok, result


def test_manifest_contents():
    manifest = json.loads((PKG / "extension.json").read_text())
    assert manifest["id"] == "lfx-diffbot"
    assert manifest["lfx"]["compat"] == ["1"]
    assert len(manifest["bundles"]) == 1
    assert manifest["bundles"][0]["name"] == "diffbot"
    assert manifest["bundles"][0]["path"] == "components/diffbot"


def test_version_sync():
    manifest = json.loads((PKG / "extension.json").read_text())
    assert _pyproject()["project"]["version"] == manifest["version"]


def test_packaging_metadata():
    project = _pyproject()["project"]
    assert project["entry-points"]["langflow.extensions"] == {"lfx-diffbot": "lfx_diffbot"}
    assert project["license"] == "MIT"
    assert project["authors"] == [{"name": "Diffbot", "email": "support@diffbot.com"}]

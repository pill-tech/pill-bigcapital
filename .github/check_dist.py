"""Check what `uv build` made: one pure-Python wheel and one sdist, Apache-2.0 with its
LICENSE, no dependencies, one console script, and only the package's own files."""
import glob
import tarfile
import zipfile

wheels = glob.glob("dist/pill_bigcapital-*-py3-none-any.whl")
sdists = glob.glob("dist/pill_bigcapital-*.tar.gz")
assert len(wheels) == 1, f"expected one pure-Python wheel, got {wheels}"
assert len(sdists) == 1, f"expected one sdist, got {sdists}"

with zipfile.ZipFile(wheels[0]) as wheel:
    names = wheel.namelist()
    meta = wheel.read(next(n for n in names if n.endswith(".dist-info/METADATA"))).decode()
    entry_points = wheel.read(next(n for n in names if n.endswith(".dist-info/entry_points.txt"))).decode()
    licence = next((n for n in names if n.endswith(".dist-info/licenses/LICENSE")), None)
    assert licence and "Apache License" in wheel.read(licence).decode(), "the Apache-2.0 LICENSE is in the wheel"
assert "License-Expression: Apache-2.0" in meta, "License-Expression: Apache-2.0"
assert "Requires-Dist" not in meta, "no dependencies"
assert "bigcapital = pill_bigcapital.cli:main" in entry_points, entry_points
outside = [n for n in names if not (n.startswith("pill_bigcapital/") or n.startswith("pill_bigcapital-"))]
assert not outside, f"files outside the package: {outside}"
assert not any("pill-integration" in n or n.startswith("tests/") for n in names), names

with tarfile.open(sdists[0]) as sdist:
    members = sdist.getnames()
assert not any("/pill-integration/" in m or "/.github/" in m for m in members), f"the sdist holds only the package: {members}"

print("wheel:", wheels[0], *names, sep="\n  ")
print("sdist:", sdists[0], *members, sep="\n  ")

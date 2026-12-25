"""Check version and build identity. This command never creates tags or publishes files."""

import argparse
import hashlib
import re
import subprocess
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

from dailies import __version__
from dailies.assistants import integration_order
from dailies.changelog import RELEASES

NUMBER = r"(?:0|[1-9][0-9]*)"
STABLE = rf"{NUMBER}\.{NUMBER}\.{NUMBER}"


def validate_version(project, runtime, releases, tag=None):
    version = project["version"]
    if project["name"] != "dailies-tracker" or not re.fullmatch(rf"{STABLE}(?:\.dev{NUMBER})?", version):
        raise ValueError("Expected dailies-tracker with X.Y.Z or X.Y.Z.devN")
    if runtime != version or releases[0]["version"] != version:
        raise ValueError("pyproject.toml, runtime and first changelog version must match")
    preview = ".dev" in version
    if releases[0]["status"] != ("Preview" if preview else "Released"):
        raise ValueError("Changelog status disagrees with the version")
    prior = integration_order(version)
    for entry in releases[1:]:
        historical = entry["version"]
        if re.fullmatch(rf"{STABLE}\.dev{NUMBER}", historical):
            valid = entry["status"] == "Preview"
        else:
            valid = re.fullmatch(STABLE, historical) and entry["status"] in ("Released", "Tagged")
        if not valid:
            raise ValueError("Historical version and status must agree")
        current = integration_order(historical)
        if current >= prior:
            raise ValueError("List versions in descending order without duplicates")
        prior = current
    if tag is not None and (preview or tag != "v" + version):
        raise ValueError("Only the exact stable vX.Y.Z tag may publish")
    return version


def check_tag(tag, cwd="."):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()

    ref = "refs/tags/" + tag
    if git("cat-file", "-t", ref) != "tag":
        raise ValueError("Release tags must be annotated")
    head = git("rev-parse", "HEAD")
    if git("rev-parse", ref + "^{commit}") != head:
        raise ValueError("Tag does not identify this checkout")
    git("merge-base", "--is-ancestor", head, "refs/remotes/origin/main")
    return git("rev-parse", ref)


def check_completed(cwd="."):
    """Refuse a tag unless the commit is a finished checkpoint: no pending fragments, no uncovered work."""
    from tools import checkpoint

    pending = checkpoint.pending_count(cwd)
    if pending:
        raise ValueError(f"{pending} pending fragment(s) remain. Run a checkpoint before tagging")
    absent = checkpoint.missing_issues(cwd, set())
    if absent:
        numbers = ", ".join(f"#{n}" for n in absent)
        raise ValueError(f"Work cited since the last checkpoint is not released: {numbers}")


def verify_metadata(data, version, requires_python):
    fields = BytesParser().parsebytes(data, headersonly=True)
    if fields["Name"] != "dailies-tracker" or fields["Version"] != version:
        raise ValueError("Incorrect distribution name or version")
    if fields.get_all("Requires-Python") != [requires_python]:
        raise ValueError("Distribution Requires-Python must match pyproject.toml")


def check_members(archive, names, expected):
    members = set(names)
    if len(names) != len(members):
        raise ValueError(f"Duplicate file in {archive}")
    if members != expected:
        raise ValueError(
            f"{archive} package files differ from the checkout. "
            f"Missing {sorted(expected - members)}, unexpected {sorted(members - expected)}"
        )


def verify_pax(sdist):
    """Refuse GNU tar headers, which PyPI will stop accepting: https://packaging.python.org/en/latest/specifications/source-distribution-format/"""
    for item in sdist:
        # A member can have an extended header before its own; both must be POSIX.
        for offset in (item.offset, item.offset_data - tarfile.BLOCKSIZE):
            sdist.fileobj.seek(offset)
            header = sdist.fileobj.read(tarfile.BLOCKSIZE)
            if header[257:265] != tarfile.POSIX_MAGIC:
                raise ValueError(
                    f"Source archive is not in pax tar format: {item.name}. Build with uv 0.13 or newer"
                )


def verify_dist(folder, version, requires_python, *, root=Path(".")):
    stem = f"dailies_tracker-{version}"
    wheel = folder / (stem + "-py3-none-any.whl")
    source = folder / (stem + ".tar.gz")
    if set(folder.iterdir()) - {folder / ".gitignore", folder / "SHA256SUMS"} != {wheel, source}:
        raise ValueError("Expected exactly one matching wheel and source archive")
    with zipfile.ZipFile(wheel) as whl, tarfile.open(source, "r:gz") as sdist:
        expected = {
            path.relative_to(root).as_posix()
            for path in (root / "dailies").rglob("*")
            if path.is_file() and "__pycache__" not in path.relative_to(root).parts
        }
        wheel_files = [item.filename for item in whl.infolist() if not item.is_dir()]
        source_files = [item.name for item in sdist if not item.isdir()]
        # The backend generates distribution metadata separately from package files.
        info = stem + ".dist-info/"
        metadata = {
            info + f for f in ("METADATA", "WHEEL", "RECORD", "entry_points.txt", "licenses/LICENSE")
        }
        packaging = {
            stem + "/" + f
            for f in ("PKG-INFO", "pyproject.toml", "pyproject.toml.orig", "LICENSE", "PYPI.md")
        }
        verify_pax(sdist)
        check_members("wheel", wheel_files, expected | metadata)
        check_members("source archive", source_files, {stem + "/" + name for name in expected} | packaging)
        verify_metadata(whl.read(info + "METADATA"), version, requires_python)
        verify_metadata(sdist.extractfile(stem + "/PKG-INFO").read(), version, requires_python)
        for name in sorted(expected):
            data = (root / name).read_bytes()
            if whl.read(name) != data or sdist.extractfile(stem + "/" + name).read() != data:
                raise ValueError(f"Package contents differ from the checkout: {name}")
    return "".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in (wheel, source))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag")
    parser.add_argument("--dist", type=Path)
    parser.add_argument("--output", type=Path, help="GitHub Actions output file")
    args = parser.parse_args()
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = validate_version(project, __version__, RELEASES, args.tag)
    tag_object = ""
    if args.tag:
        tag_object = check_tag(args.tag)
        check_completed()
    if args.dist:
        checksums = verify_dist(args.dist, version, project["requires-python"])
        (args.dist / "SHA256SUMS").write_text(checksums, encoding="ascii")
        print(checksums, end="")
    if args.output:
        with args.output.open("a", encoding="utf-8") as output:
            print(f"version={version}\ntag_object={tag_object}", file=output)
    print(f"Verified dailies-tracker {version}")


if __name__ == "__main__":
    main()

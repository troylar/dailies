"""Check version and build identity. This command never creates tags or publishes files."""

import argparse
import hashlib
import re
import subprocess
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

from dailies import __version__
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
    prior = tuple(map(int, version.split(".")[:3]))
    for entry in releases[1:]:
        if entry["status"] != "Released" or not re.fullmatch(STABLE, entry["version"]):
            raise ValueError("Historical releases must be stable")
        current = tuple(map(int, entry["version"].split(".")))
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


def verify_metadata(data, version):
    fields = BytesParser().parsebytes(data, headersonly=True)
    if fields["Name"] != "dailies-tracker" or fields["Version"] != version:
        raise ValueError("Incorrect distribution name or version")


def verify_dist(folder, version):
    stem = f"dailies_tracker-{version}"
    wheel = folder / (stem + "-py3-none-any.whl")
    source = folder / (stem + ".tar.gz")
    if set(folder.iterdir()) - {folder / ".gitignore", folder / "SHA256SUMS"} != {wheel, source}:
        raise ValueError("Expected exactly one matching wheel and source archive")
    with zipfile.ZipFile(wheel) as whl, tarfile.open(source, "r:gz") as sdist:
        verify_metadata(whl.read(stem + ".dist-info/METADATA"), version)
        verify_metadata(sdist.extractfile(stem + "/PKG-INFO").read(), version)
        for local in Path("dailies").rglob("*"):
            if local.is_file() and "__pycache__" not in local.parts:
                name = local.as_posix()
                data = local.read_bytes()
                if whl.read(name) != data or sdist.extractfile(stem + "/" + name).read() != data:
                    raise ValueError(f"Package contents differ from the checkout: {name}")
    return "".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in (wheel, source))


def main():
    import tomllib  # The release job uses Python 3.13. The runtime still supports 3.9.

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag")
    parser.add_argument("--dist", type=Path)
    parser.add_argument("--output", type=Path, help="GitHub Actions output file")
    args = parser.parse_args()
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = validate_version(project, __version__, RELEASES, args.tag)
    tag_object = check_tag(args.tag) if args.tag else ""
    if args.dist:
        checksums = verify_dist(args.dist, version)
        (args.dist / "SHA256SUMS").write_text(checksums, encoding="ascii")
        print(checksums, end="")
    if args.output:
        with args.output.open("a", encoding="utf-8") as output:
            print(f"version={version}\ntag_object={tag_object}", file=output)
    print(f"Verified dailies-tracker {version}")


if __name__ == "__main__":
    main()

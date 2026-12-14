"""Compare public PyPI file digests with an approved Dailies manifest."""

import argparse
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

RETRYABLE_STATUS = {404, 408, 429, 500, 502, 503, 504}
RETRY_DELAYS = (5, 10, 15, 20, 30, 30, 30, 30)


def expected_hashes(version, manifest):
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Expected a stable X.Y.Z version")
    stem = f"dailies_tracker-{version}"
    required = {f"{stem}-py3-none-any.whl", f"{stem}.tar.gz"}
    expected = {}
    for line in manifest.splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (\S+)", line)
        if not match or match[2] not in required or match[2] in expected:
            raise ValueError("Invalid entry in the approved manifest")
        expected[match[2]] = match[1]
    if set(expected) != required:
        raise ValueError("The approved manifest must contain the wheel and source archive")
    return expected


def matches_index(document, expected):
    seen = set()
    for item in document["urls"]:
        name = item["filename"]
        if name not in expected or name in seen:
            raise ValueError("Unexpected or duplicate PyPI file")
        if item["digests"]["sha256"] != expected[name]:
            raise ValueError(f"PyPI SHA-256 mismatch for {name}")
        seen.add(name)
    return seen == set(expected)


def verify(version, expected, *, fetch=urlopen, sleep=time.sleep):
    for attempt, delay in enumerate((*RETRY_DELAYS, None), start=1):
        request = Request(
            f"https://pypi.org/pypi/dailies-tracker/{version}/json?verify={uuid4().hex}",
            headers={"Cache-Control": "no-cache", "Accept": "application/json"},
        )
        try:
            with fetch(request, timeout=10) as response:
                if matches_index(json.load(response), expected):
                    return
            reason = "Index lists only some of the approved files"
        except HTTPError as error:
            error.close()
            if error.code not in RETRYABLE_STATUS:
                raise
            reason = f"PyPI returned HTTP {error.code}"
        except (URLError, TimeoutError) as error:
            reason = f"Temporary transport error ({type(error).__name__})"
        if delay is None:
            raise TimeoutError(
                f"Public PyPI verification did not converge after {attempt} attempts. {reason}."
            )
        print(f"{reason}. Retrying verification in {delay}s.", flush=True)
        sleep(delay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        expected = expected_hashes(args.version, args.manifest.read_text(encoding="ascii"))
        verify(args.version, expected)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"Public PyPI verification failed. {error}\n")
    print("Public PyPI digests match both approved Dailies artifacts.")


if __name__ == "__main__":
    main()

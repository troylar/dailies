#!/usr/bin/env bash
# Try a server image the way a new user would, without giving it a network.
set -euo pipefail
image=$1
home=$(mktemp -d)
trap 'docker rm -f dailies-try >/dev/null 2>&1 || true; sudo rm -rf "$home"' EXIT
mkdir "$home/secrets"
echo not-a-real-secret > "$home/secrets/github"
cat > "$home/settings.toml" <<'TOML'
[address]
owner = "olive@example.com"
url = "https://dailies.test:8443"
[sign_in.github]
enabled = true
client_id = "try"
client_secret_file = "secrets/github"
TOML
chmod -R go= "$home"

if [ "${2:-}" = "--old-processor" ]; then
  # Nehalem has no AVX or AVX2. A library that needs either stops with "illegal instruction".
  root=$(mktemp -d)
  docker create --name dailies-try "$image" >/dev/null
  docker export dailies-try | sudo tar -x -C "$root"
  sudo cp "$(command -v qemu-x86_64-static)" "$root/qemu"
  sudo cp -r "$home/." "$root/dailies/"
  sudo mount --bind /dev "$root/dev"
  old() { sudo chroot "$root" /qemu -cpu Nehalem /server/bin/python -I "$@"; }
  code=0
  old -c '
import os, sys, threading, time
os.environ.update(DAILIES_SERVER_SETTINGS="/dailies/settings.toml", HOME="/tmp")
from pathlib import Path
import uvicorn
from dailies.server import serve, settings, tls
chosen = settings.load(Path("/dailies/settings.toml"))
assert "/invite#" in serve.prepare(chosen)
server = uvicorn.Server(serve.configure(chosen))
threading.Thread(target=server.run, daemon=True).start()
while not server.started:
    time.sleep(0.1)
rows = tls.probe("127.0.0.1", 8443, chosen.host, chosen.folder / "self-signed.crt")
print(*rows, sep="\n")
assert [row["accepted"] for row in rows] == [True, True, False, False, False]
assert serve.healthy(chosen)
tls.self_signed(chosen.folder, chosen.host, tls.QUANTUM)
print("Works without AVX2.")
server.should_exit = True
' || code=$?
  sudo umount "$root/dev"
  sudo rm -rf "$root"
  exit "$code"
fi

test "$(docker inspect -f '{{.Config.User}}' "$image")" = "10001:10001"
docker run -d --name dailies-try --network none --read-only --tmpfs /tmp --cap-drop ALL \
  --security-opt no-new-privileges --user "$(id -u):$(id -g)" -v "$home:/dailies" "$image" >/dev/null
for _ in $(seq 30); do
  docker exec dailies-try dailies-server health && break
  sleep 1
done
docker exec dailies-try dailies-server health
# The account has only a number here, and people must still be able to manage the server.
docker exec dailies-try dailies-server person list | grep -q "olive@example.com"
docker logs dailies-try 2>&1 | grep -q "https://dailies.test:8443/invite#"
result=$(docker exec dailies-try dailies-server tls)
echo "$result"
test "$(grep -c ': accepted' <<<"$result")" = 2
test "$(grep -c 'MLKEM.*: accepted.*TLS_AES_256_GCM_SHA384' <<<"$result")" = 2
echo "The image works."

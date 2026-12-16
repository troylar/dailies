#!/usr/bin/env bash
# Exercise the workflow helper without access to real sudo or APT.
set -euo pipefail
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
sed "s|^sources=/etc/apt/sources.list.d/ubuntu.sources$|sources='$fixture/ubuntu.sources'|" \
    tools/ci-keyring.sh > "$fixture/setup"
grep -Fqx "sources='$fixture/ubuntu.sources'" "$fixture/setup"
cat > "$fixture/sudo" <<'MOCK'
#!/bin/bash
echo "$*" >> "$PATH/calls"
if [[ $* == *" $fail "* ]]; then exit 42; fi
MOCK
chmod +x "$fixture/sudo"
check() {
    local actual=0
    : > "$fixture/calls"
    PATH="$fixture" fail="$1" /bin/bash "$fixture/setup" || actual=$?
    [[ "$actual" == "$2" ]]
    diff -u "$fixture/expected" "$fixture/calls"
}

: > "$fixture/expected"
check missing 1
touch "$fixture/gnome-keyring-daemon"
chmod +x "$fixture/gnome-keyring-daemon"
check present 0
rm "$fixture/gnome-keyring-daemon"

echo 'Types: deb' > "$fixture/ubuntu.sources"
apt="apt-get -o Dir::Etc::sourcelist=$fixture/ubuntu.sources -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=false"
echo "$apt update --error-on=any -qq" > "$fixture/expected"
check update 42
echo "$apt install -y --no-install-recommends gnome-keyring" >> "$fixture/expected"
check install 42
check success 0

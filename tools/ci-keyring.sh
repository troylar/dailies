#!/usr/bin/env bash
# For GitHub's Ubuntu 24.04 runners only.
set -euo pipefail

if command -v gnome-keyring-daemon >/dev/null; then
    exit 0
fi

sources=/etc/apt/sources.list.d/ubuntu.sources
if [[ ! -s "$sources" ]]; then
    echo "Cannot install gnome-keyring without $sources" >&2
    exit 1
fi

# Do not refresh unrelated feeds or remove their index files.
apt=(sudo apt-get -o "Dir::Etc::sourcelist=$sources" -o Dir::Etc::sourceparts=-
     -o APT::Get::List-Cleanup=false)
"${apt[@]}" update --error-on=any -qq
"${apt[@]}" install -y --no-install-recommends gnome-keyring

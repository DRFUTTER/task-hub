#!/usr/bin/env bash
nix-shell "$(dirname "$0")/shell.nix" --run "python3 $(dirname "$0")/tm.py$(printf ' %q' "$@")"

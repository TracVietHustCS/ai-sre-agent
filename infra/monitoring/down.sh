#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
kubectl delete -f "$DIR/" --ignore-not-found

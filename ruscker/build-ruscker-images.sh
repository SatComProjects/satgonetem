#!/usr/bin/env bash
# Build the SatGoNetEm node image and import its rootfs into rusckerd.
#
# Usage:
#   ruscker/build-ruscker-images.sh
#   IMAGE=satgonetem-ruscker:latest RUSCKER_ENDPOINT=unix:///run/ruscker/rusckerd.sock \
#       ruscker/build-ruscker-images.sh
#
# The ruscker CLI must be installed and able to reach the daemon; the daemon
# must run as root with overlayfs, netlink, and cgroup v2 support (see the
# ruscker v0.4.0 user guide).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="${IMAGE:-satgonetem-ruscker:latest}"
RUSCKER_ENDPOINT="${RUSCKER_ENDPOINT:-unix:///run/ruscker/rusckerd.sock}"
RUSCKER_BIN="${RUSCKER_BIN:-ruscker}"

command -v docker >/dev/null 2>&1 || {
  echo "error: docker is required" >&2
  exit 1
}
command -v "${RUSCKER_BIN}" >/dev/null 2>&1 || {
  echo "error: ${RUSCKER_BIN} is required to import the image" >&2
  exit 1
}

echo "Building ${IMAGE} from ${SCRIPT_DIR}/Dockerfile"
docker build --tag "${IMAGE}" "${SCRIPT_DIR}"

container_id="$(docker create "${IMAGE}")"
tarball=""
cleanup() {
  docker rm -f "${container_id}" >/dev/null 2>&1 || true
  if [[ -n "${tarball}" ]]; then
    rm -f "${tarball}"
  fi
}
trap cleanup EXIT
tarball="$(mktemp "${TMPDIR:-/tmp}/satgonetem-ruscker.XXXXXX.tar")"

echo "Exporting rootfs to ${tarball}"
docker export "${container_id}" --output "${tarball}"

echo "Importing ${tarball} as ${IMAGE} into ${RUSCKER_ENDPOINT}"
"${RUSCKER_BIN}" --endpoint "${RUSCKER_ENDPOINT}" \
  image import "${tarball}" "${IMAGE}"

echo "Imported ${IMAGE}"
echo "Set NetworkConfig(network_launcher=\"RUSCKER\", ruscker_image=\"${IMAGE}\")"

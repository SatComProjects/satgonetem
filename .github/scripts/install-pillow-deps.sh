#!/usr/bin/env bash
# Required while Pillow is built from the upstream ImageMath fix.
set -eu
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends libjpeg-dev zlib1g-dev

#!/bin/sh
set -eu
CONFIG=${1:-config.xml}
OPERATION=${2:-all}
python3 -m src --config "$CONFIG" --operation "$OPERATION"

#!/bin/sh
# Tests, sample run and benchmark (used by the container).
set -eu
python -m pytest
python -m bondengine demo
python -m bondengine bench --size 20000

#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec ./plugins/ai-qa-center/python/python -IBS -X utf8 "$PWD/install.py"

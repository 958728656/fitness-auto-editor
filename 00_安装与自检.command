#!/bin/bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd -P)"
exec /bin/bash "$here/运行环境/start.sh" setup "$@"

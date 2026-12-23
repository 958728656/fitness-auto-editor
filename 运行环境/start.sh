#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
RT="$ROOT/运行环境"
PY="$RT/.venv/bin/python"
export PYTHONUTF8=1 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export HF_HUB_OFFLINE=1 UV_HTTP_TIMEOUT=150
unset PYTHONHOME PYTHONPATH
if [[ "$(uname -s)" != Darwin ]]; then echo '此入口用于 Mac。Windows 请运行同名 cmd。' >&2; exit 1; fi
if [[ "$(/usr/sbin/sysctl -in sysctl.proc_translated 2>/dev/null || true)" == "1" ]]; then
    exec /usr/bin/arch -arm64 /bin/bash "$0" "$@"
fi
case "$(uname -m)" in
    arm64)
        target=aarch64-apple-darwin
        url="https://files.pythonhosted.org/packages/c7/26/c84580dfec5a87c36fb1218eac17c5194fa3e58e2a9232cf085d69eb6bed/uv-0.11.16-py3-none-macosx_11_0_arm64.whl"
        expected="c75f9b5bac49b97131973910c220feac60fe47b10a333941b237ff0ae4b36721" ;;
    x86_64)
        target=x86_64-apple-darwin
        url="https://files.pythonhosted.org/packages/45/78/d5ca91c636ac88e902b6b3ff31ad32d2d02663232d844aff871467a323d2/uv-0.11.16-py3-none-macosx_10_12_x86_64.whl"
        expected="01172238a75e42a5a55d12555cd9ec98bee24249f3645b98a4b32eb5f1ff5e43" ;;
    *) echo '无法识别处理器架构。' >&2; exit 1 ;;
esac
mode="$1"
shift
if [[ "$mode" == setup || ! -x "$PY" || ! -f "$RT/.venv/.ready" ]]; then
    echo "正在准备 $target 的独立环境。首次安装需要联网。"
    mkdir -p "$RT/.tools"
    uv="$RT/.tools/uv-$target"
    if [[ ! -x "$uv" ]]; then
        archive="$RT/.tools/uv-$target.whl"
        /usr/bin/curl --fail --location --retry 3 --connect-timeout 30 "$url" -o "$archive"
        actual="$(/usr/bin/shasum -a 256 "$archive" | /usr/bin/awk '{print $1}')"
        if [[ "$actual" != "$expected" ]]; then echo 'uv 文件校验失败，请重新运行。' >&2; exit 1; fi
        /usr/bin/unzip -p "$archive" '*/scripts/uv' > "$uv.new"
        test -s "$uv.new"
        chmod 755 "$uv.new"
        mv -f "$uv.new" "$uv"
    fi
    if [[ ! -x "$PY" ]]; then
        "$uv" venv --managed-python --python 3.11 "$RT/.venv"
    fi
    "$uv" pip install --python "$PY" --only-binary :all: --no-deps --require-hashes -r "$RT/依赖/$target.txt"
    "$PY" -B -X utf8 -u "$RT/check.py"
    [[ "$mode" != setup ]] || exit 0
fi
exec "$PY" -B -X utf8 -u "$ROOT/自动成片/build.py" "$@"

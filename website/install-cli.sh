#!/usr/bin/env bash
set -euo pipefail

BASE="https://jun-genyan.github.io/AnY_Agents_and_You/"
if [[ ${ANY_CLI_TEST_SOURCE:-} =~ ^http://127\.0\.0\.1:[0-9]+/$ ]]; then
  BASE=$ANY_CLI_TEST_SOURCE
fi
original_path=${PATH:-}
uv_dir="${XDG_DATA_HOME:-$HOME/.local/share}/any-cli/bootstrap"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:${PATH:-/usr/bin:/bin}"

check_python() {
  local bin="${1:-}" probe_dir=""
  [[ -n "$bin" && -x "$bin" ]] || return 1
  # Apple's placeholder can pop up the Xcode Command Line Tools installer.
  if [[ $(uname -s) == Darwin && "$bin" == /usr/bin/python3 ]]; then return 1; fi
  "$bin" -c 'import sys, venv, ensurepip; raise SystemExit(sys.version_info < (3, 11))' >/dev/null 2>&1 || return 1
  probe_dir=$(mktemp -d "${TMPDIR:-/tmp}/any-venv-probe-XXXXXX") || return 1
  if "$bin" -m venv "$probe_dir" >/dev/null 2>&1 && "$probe_dir/bin/python" -m pip --version >/dev/null 2>&1; then
    rm -rf "$probe_dir"
    return 0
  fi
  rm -rf "$probe_dir"
  return 1
}

find_uv() {
  if command -v uv >/dev/null 2>&1; then
    command -v uv
    return 0
  fi
  if [[ -x "$HOME/.local/bin/uv" ]]; then
    printf '%s\n' "$HOME/.local/bin/uv"
    return 0
  fi
  if [[ -x "$uv_dir/uv" ]]; then
    printf '%s\n' "$uv_dir/uv"
    return 0
  fi
  return 1
}

find_python() {
  local candidate uv_bin py seen=""
  for candidate in \
    "$(command -v python3 || true)" \
    /opt/homebrew/bin/python3 \
    /usr/local/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
    /usr/bin/python3; do
    [[ -n "$candidate" ]] || continue
    case ":$seen:" in
      *":$candidate:"*) continue ;;
    esac
    seen="${seen}:$candidate"
    if check_python "$candidate"; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  if uv_bin=$(find_uv); then
    for ver in 3.12 3.11 3.13; do
      py=$("$uv_bin" python find "$ver" 2>/dev/null || true)
      if check_python "$py"; then
        printf '%s\n' "$py"
        return 0
      fi
    done
  fi
  return 1
}

install_only=0
for arg in "$@"; do
  if [[ "$arg" == "--install-only" ]]; then
    install_only=1
  fi
done

if [[ ${ANY_CLI_MANAGED_PYTHON:-0} == 1 ]] || ! py=$(find_python); then
  echo "未检测到可用的 Python 3.11+（含 venv）环境，正在自动配置独立 Python 运行环境…"
  if ! uv_bin=$(find_uv); then
    case "$(uname -m)" in
      arm64|aarch64) arch=aarch64 ;;
      amd64|x86_64) arch=x86_64 ;;
      *) echo "请先安装适用于当前架构的 uv 或 Python 3.11+" >&2; exit 1 ;;
    esac
    case "$(uname -s)" in
      Darwin) target="$arch-apple-darwin" ;;
      Linux)
        target="$arch-unknown-linux-gnu"
        if [[ $(ldd --version 2>&1 || true) == *musl* ]]; then target="$arch-unknown-linux-musl"; fi ;;
      *) echo "请先安装 uv 或 Python 3.11+" >&2; exit 1 ;;
    esac
    # SHA-256 from the official astral-sh/uv 0.13.9 release assets.
    case "$target" in
      aarch64-apple-darwin) expected=5aeca67f2283f75235de40d0bd9c0a5bbc5fce23b6d48b3bf9fa1b2db08382ca ;;
      aarch64-unknown-linux-gnu) expected=0797542018e541a9288855df555c8077eed06f7a47d206362030480e8ecc9f3d ;;
      aarch64-unknown-linux-musl) expected=37fbb7c5bc66cf99c12aa881949d216181e201dec449772c4329e56487d61179 ;;
      x86_64-apple-darwin) expected=617a3211261b0fc739562f0071aa34e9739797c510208ede8e2977c30903d041 ;;
      x86_64-unknown-linux-gnu) expected=a7fbaff2b9a271d85c1bdb540941090fd1ce011797b4abeb48e4dcd39c2471d5 ;;
      x86_64-unknown-linux-musl) expected=58ccf5f1792b8a5a88d01bc910ea131a8b3db4a319a17ad5fad75e0845a3e271 ;;
      *) exit 1 ;;
    esac
    mkdir -p "$uv_dir"
    stage=$(mktemp -d "$uv_dir/.uv-XXXXXX")
    trap 'rm -rf "$stage"' EXIT
    archive="$stage/uv.tar.gz"
    curl --proto '=https' --proto-redir '=https' -fsSL "https://github.com/astral-sh/uv/releases/download/0.13.9/uv-$target.tar.gz" -o "$archive"
    if command -v sha256sum >/dev/null 2>&1; then
      actual=$(sha256sum "$archive")
    else
      actual=$(shasum -a 256 "$archive")
    fi
    [[ ${actual%% *} == "$expected" ]] || { echo "uv 校验失败" >&2; exit 1; }
    tar -xzf "$archive" -C "$stage" "uv-$target/uv"
    mv -f "$stage/uv-$target/uv" "$uv_dir/uv"
    rm -rf "$stage"
    trap - EXIT
    uv_bin="$uv_dir/uv"
  fi
  "$uv_bin" python install --no-bin 3.12
  py=$("$uv_bin" python find --managed-python 3.12)
fi

tmp_py=$(mktemp "${TMPDIR:-/tmp}/any-install-cli-XXXXXX.py")
trap 'rm -f "$tmp_py"' EXIT
protocol=()
if [[ $BASE == https://* ]]; then
  protocol=(--proto '=https' --proto-redir '=https')
fi
curl "${protocol[@]+"${protocol[@]}"}" -fsSL "${BASE}install-cli.py" -o "$tmp_py"

launcher=$("$py" -X utf8 "$tmp_py" --print-launcher)
rm -f "$tmp_py"

mkdir -p "$HOME/.local/bin"
shortcut="$HOME/.local/bin/any"
if [[ ! -e "$shortcut" && ! -L "$shortcut" ]]; then
  ln -s "$launcher" "$shortcut"
fi

echo "AnY CLI 已安装：$launcher"
if [[ $(readlink "$shortcut" 2>/dev/null || true) == "$launcher" && ":$original_path:" != *":$HOME/.local/bin:"* ]]; then
  echo '如需在当前终端直接输入 any，请先执行：'
  echo '  export PATH="$HOME/.local/bin:$PATH"'
fi

if [[ "$install_only" -eq 0 ]]; then
  if [[ -t 0 ]]; then
    exec "$launcher"
  elif [[ -t 1 && -r /dev/tty ]]; then
    exec "$launcher" < /dev/tty
  fi
fi

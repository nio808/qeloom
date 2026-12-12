#!/bin/sh
# QELoom user installation. No shell configuration edits or system packages.
set -eu
umask 077
base="${QELOOM_APP_DIR:-$HOME/.local/share/qeloom-app}"
bin="${QELOOM_BIN_DIR:-$HOME/.local/bin}"
release=v1.0.0
fail() { echo "qeloom: $*" >&2; exit 1; }
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) triple=x86_64-unknown-linux-gnu; sum=8c88519b0ef0af9801fcdee419bbb12116bd9e6b18e162ae093c932d8b264050 ;;
  Linux-aarch64) triple=aarch64-unknown-linux-gnu; sum=88e800834007cc5efd4675f166eb2a51e7e3ad19876d85fa8805a6fb5c922397 ;;
  Darwin-arm64) triple=aarch64-apple-darwin; sum=1f921d491ba5ffeea774eb04d6681ecee379101341cbb1500394993b541bf3f4 ;;
  Darwin-x86_64) triple=x86_64-apple-darwin; sum=f3c8e5708a84b920c18b691214d54d2b0da6b984789caae95d47c95120cb7765 ;;
  *) fail "Use glibc Linux, Ubuntu on WSL2, or macOS on x86-64 or ARM64." ;;
esac
for utility in curl tar mktemp; do command -v "$utility" >/dev/null || fail "$utility is required"; done
mkdir -p "$base" "$bin"
if [ -e "$bin/qeloom" ] || [ -L "$bin/qeloom" ]; then
  case "$(readlink "$bin/qeloom" || :)" in
    "$base"/*/.venv/bin/qeloom) ;;
    *) fail "Will not overwrite $bin/qeloom. Set QELOOM_BIN_DIR to a fresh directory." ;;
  esac
fi
get() { curl -q -fsSL --proto '=https' --retry 3 --connect-timeout 20 "$1" -o "$2"; }
verify() {
  if command -v sha256sum >/dev/null; then actual=$(sha256sum "$1"); else actual=$(shasum -a 256 "$1"); fi
  [ "${actual%% *}" = "$2" ] || fail "SHA-256 mismatch for $1"
}
echo "Installing QELoom in $base and linking $bin/qeloom. Allow 4 GiB for the full CPU stack."
dest=$(mktemp -d "$base/$release.XXXXXXXX")
if [ -n "${QELOOM_SOURCE:-}" ]; then
  cp -R "$QELOOM_SOURCE/src" "$QELOOM_SOURCE/pyproject.toml" "$QELOOM_SOURCE/uv.lock" "$dest/"
else
  get "https://codeload.github.com/nio808/qeloom/tar.gz/926147a39b2b24f0ec0a8b4526283870bed1f791" "$dest/app.tar.gz"
  verify "$dest/app.tar.gz" c2e379929fcdd2ed793c9bfa25739c36197defe5ae83e71fe4cd23790dd3a1ba
  tar -xzf "$dest/app.tar.gz" --strip-components=1 -C "$dest"
fi
get "https://github.com/astral-sh/uv/releases/download/0.11.21/uv-$triple.tar.gz" "$dest/uv.tar.gz"
verify "$dest/uv.tar.gz" "$sum"
tar -xzf "$dest/uv.tar.gz" -C "$dest" "uv-$triple/uv"
(
  cd "$dest"
  unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV
  UV_PYTHON_INSTALL_DIR="$base/python" UV_CACHE_DIR="$base/cache" \
    "./uv-$triple/uv" sync --frozen --no-dev --no-editable --python 3.12 --managed-python
)
app="$dest/.venv/bin/qeloom"
"$app" --version
ln -sfn "$app" "$bin/qeloom"
echo "Installed. Start with $bin/qeloom in a project directory."
case ":$PATH:" in *":$bin:"*) ;; *) echo "For a shorter command, add $bin to your PATH." ;; esac
case "${QELOOM_ENGINE:-auto}" in
  none) ;;
  auto) if ! "$app" doctor | grep -q '"pw": "'; then "$app" setup; fi ;;
  managed) "$app" setup ;;
  *) fail "QELOOM_ENGINE must be auto, managed or none" ;;
esac
echo "Ready. Open $bin/qeloom in a project folder. F6 opens Lab and F7 opens Fleet."

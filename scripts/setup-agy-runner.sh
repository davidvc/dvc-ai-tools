#!/usr/bin/env bash
set -euo pipefail

REPO_SLUG=""
RUNNER_DIR=""
RUNNER_NAME=""
LABELS="agy"
INSTALL_SERVICE="true"
MODE="install"
DRY_RUN="false"

usage() {
  cat <<'EOF'
Usage: setup-agy-runner.sh <owner/repo> [OPTIONS]

Install, inspect, or uninstall a self-hosted GitHub Actions runner configured
with the `agy` label so Stage 2 AI code reviews run locally using your
pre-authenticated Antigravity CLI (`agy`) subscription.

Options:
  --dir <path>         Runner directory (default: ~/actions-runners/<repo>)
  --name <name>        Runner name in GitHub (default: <hostname>-<repo>-agy)
  --labels <labels>    Comma-separated custom labels (default: agy)
  --no-service         Configure runner without installing/starting background service
  --status             Show local service status and GitHub runner registration
  --uninstall          Stop/uninstall service, deregister from GitHub, and delete directory
  --dry-run            Validate inputs and print planned setup without modifying anything
  -h, --help           Show this help message
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dir)
      RUNNER_DIR="${2:?--dir requires a value}"
      shift 2
      ;;
    --name)
      RUNNER_NAME="${2:?--name requires a value}"
      shift 2
      ;;
    --labels)
      LABELS="${2:?--labels requires a value}"
      shift 2
      ;;
    --no-service)
      INSTALL_SERVICE="false"
      shift
      ;;
    --status)
      MODE="status"
      shift
      ;;
    --uninstall)
      MODE="uninstall"
      shift
      ;;
    --dry-run)
      DRY_RUN="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [ -n "$REPO_SLUG" ]; then
        echo "Unexpected extra argument: $1" >&2
        exit 2
      fi
      REPO_SLUG="$1"
      shift
      ;;
  esac
done

if [ -z "$REPO_SLUG" ] || ! [[ "$REPO_SLUG" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]]; then
  echo "Expected repository in 'owner/repo' format (got: '${REPO_SLUG}')." >&2
  usage >&2
  exit 2
fi

REPO_NAME="${REPO_SLUG#*/}"
HOST_SHORT="$(hostname -s 2>/dev/null || hostname)"
RUNNER_DIR="${RUNNER_DIR:-$HOME/actions-runners/$REPO_NAME}"
RUNNER_NAME="${RUNNER_NAME:-${HOST_SHORT}-${REPO_NAME}-agy}"

detect_platform() {
  local os arch
  os="$(uname -s)"
  arch="$(uname -m)"
  case "$os/$arch" in
    Darwin/x86_64) echo "osx-x64" ;;
    Darwin/arm64)  echo "osx-arm64" ;;
    Linux/x86_64)  echo "linux-x64" ;;
    Linux/aarch64|Linux/arm64) echo "linux-arm64" ;;
    *)
      echo "Unsupported OS/architecture: $os/$arch" >&2
      exit 1
      ;;
  esac
}

verify_sha256() {
  local expected_hex="$1"
  local file_path="$2"
  local actual_hex
  if command -v shasum >/dev/null 2>&1; then
    actual_hex="$(shasum -a 256 "$file_path" | awk '{print $1}')"
  elif command -v sha256sum >/dev/null 2>&1; then
    actual_hex="$(sha256sum "$file_path" | awk '{print $1}')"
  else
    echo "Neither shasum nor sha256sum found; cannot verify runner download." >&2
    exit 1
  fi
  if [ "$actual_hex" != "$expected_hex" ]; then
    echo "SHA-256 mismatch for $file_path (expected $expected_hex, got $actual_hex)." >&2
    exit 1
  fi
}

require_cmd() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Required command not found in PATH: $cmd" >&2
    exit 1
  fi
}

PLATFORM="$(detect_platform)"

if [ "$DRY_RUN" = "true" ]; then
  cat <<EOF
Dry run — no changes made:
  Mode:        $MODE
  Repository:  $REPO_SLUG
  Platform:    $PLATFORM
  Runner name: $RUNNER_NAME
  Labels:      $LABELS
  Directory:   $RUNNER_DIR
  Service:     $INSTALL_SERVICE
EOF
  exit 0
fi

require_cmd gh

if [ "$MODE" = "status" ]; then
  echo "GitHub runners registered on $REPO_SLUG:"
  gh api "repos/$REPO_SLUG/actions/runners" \
    --jq '.runners[] | "  \(.name)  status=\(.status)  busy=\(.busy)  labels=\([.labels[].name] | join(","))"' \
    || true
  if [ -x "$RUNNER_DIR/svc.sh" ]; then
    echo ""
    echo "Local service status ($RUNNER_DIR):"
    (cd "$RUNNER_DIR" && ./svc.sh status) || true
  else
    echo ""
    echo "No runner installed at $RUNNER_DIR."
  fi
  exit 0
fi

if [ "$MODE" = "uninstall" ]; then
  if [ ! -d "$RUNNER_DIR" ]; then
    echo "Runner directory does not exist: $RUNNER_DIR"
    exit 0
  fi
  if [ -x "$RUNNER_DIR/svc.sh" ]; then
    (cd "$RUNNER_DIR" && ./svc.sh stop) || true
    (cd "$RUNNER_DIR" && ./svc.sh uninstall) || true
  fi
  if [ -x "$RUNNER_DIR/config.sh" ] && [ -f "$RUNNER_DIR/.runner" ]; then
    REMOVE_TOKEN="$(gh api -X POST "repos/$REPO_SLUG/actions/runners/remove-token" --jq '.token')"
    (cd "$RUNNER_DIR" && ./config.sh remove --token "$REMOVE_TOKEN")
    unset REMOVE_TOKEN
  fi
  rm -rf "$RUNNER_DIR"
  echo "Removed self-hosted runner '$RUNNER_NAME' from $REPO_SLUG and deleted $RUNNER_DIR."
  exit 0
fi

# Install mode
require_cmd curl
require_cmd tar
require_cmd agy

if ! agy login --status >/dev/null 2>&1; then
  echo "Antigravity CLI (agy) is not signed in. Run 'agy login' first." >&2
  exit 1
fi

echo "Fetching latest GitHub Actions runner release for $PLATFORM..."
ASSET_INFO="$(gh api repos/actions/runner/releases/latest \
  --jq ".assets[] | select(.name | test(\"^actions-runner-${PLATFORM}-[0-9.]+\\\\.tar\\\\.gz$\")) | [.name, .browser_download_url, (.digest // \"\")] | @tsv" | head -n 1)"

if [ -z "$ASSET_INFO" ]; then
  echo "Could not locate actions/runner tarball for platform '$PLATFORM'." >&2
  exit 1
fi

IFS=$'\t' read -r ASSET_NAME ASSET_URL ASSET_DIGEST <<< "$ASSET_INFO"
mkdir -p "$RUNNER_DIR"

if [ ! -x "$RUNNER_DIR/config.sh" ]; then
  TMP_TAR="$(mktemp "${TMPDIR:-/tmp}/${ASSET_NAME}.XXXXXX")"
  trap 'rm -f "$TMP_TAR"' EXIT
  echo "Downloading $ASSET_NAME..."
  curl -fsSL "$ASSET_URL" -o "$TMP_TAR"
  if [[ "$ASSET_DIGEST" == sha256:* ]]; then
    verify_sha256 "${ASSET_DIGEST#sha256:}" "$TMP_TAR"
    echo "Verified SHA-256 digest."
  fi
  tar -xzf "$TMP_TAR" -C "$RUNNER_DIR"
  rm -f "$TMP_TAR"
  trap - EXIT
else
  echo "Reusing existing runner binaries in $RUNNER_DIR."
fi

if [ -x "$RUNNER_DIR/svc.sh" ]; then
  (cd "$RUNNER_DIR" && ./svc.sh stop) >/dev/null 2>&1 || true
fi

echo "Registering runner '$RUNNER_NAME' on $REPO_SLUG with labels '$LABELS'..."
REG_TOKEN="$(gh api -X POST "repos/$REPO_SLUG/actions/runners/registration-token" --jq '.token')"
(
  cd "$RUNNER_DIR"
  ./config.sh \
    --url "https://github.com/$REPO_SLUG" \
    --token "$REG_TOKEN" \
    --name "$RUNNER_NAME" \
    --labels "$LABELS" \
    --work "_work" \
    --unattended \
    --replace
)
unset REG_TOKEN

if [ "$INSTALL_SERVICE" = "true" ]; then
  echo "Installing and starting background runner service..."
  (
    cd "$RUNNER_DIR"
    ./svc.sh uninstall >/dev/null 2>&1 || true
    ./svc.sh install
    ./svc.sh start
    ./svc.sh status
  )
fi

echo ""
echo "Self-hosted agy runner '$RUNNER_NAME' is ready for $REPO_SLUG."
echo "Check status anytime with: $0 $REPO_SLUG --status"

#!/usr/bin/env bash
set -euo pipefail

FLUTTER_VERSION="3.41.7"
FLUTTER_COMMIT="cc0734ac716fbb8b90f3f9db8020958b1553afa7"
FLUTTER_DIR="/tmp/flutter-$FLUTTER_VERSION"

if [ ! -x "$FLUTTER_DIR/bin/flutter" ]; then
  git clone --depth 1 --branch "$FLUTTER_VERSION" https://github.com/flutter/flutter.git "$FLUTTER_DIR"
fi

test "$(git -C "$FLUTTER_DIR" rev-parse HEAD)" = "$FLUTTER_COMMIT"
export PATH="$FLUTTER_DIR/bin:$PATH"
flutter config --enable-web
flutter pub get --enforce-lockfile

# All hosted DEV builds use the existing fail-closed guest entry. A Vercel
# production target is not clinical production authorization. The protected
# DEV artifact is static-only: publish build/web, never the legacy API bridge.
IAMINA_REVIEW_VERCEL_PROJECT_ID="prj_AYaUi32KTDHak8I7dmdQpDrqd8SI"
IAMINA_W01_SESSION_PROBE=false
IAMINA_D2_PREVIEW_SAME_ORIGIN=false

if [ -n "${VERCEL_PROJECT_ID:-}" ] || [ -n "${VERCEL_ENV:-}" ] || [ -n "${VERCEL:-}" ]; then
  if [ "${VERCEL_PROJECT_ID:-}" != "$IAMINA_REVIEW_VERCEL_PROJECT_ID" ]; then
    echo "ERROR: refusing hosted Flutter build for unknown project" >&2
    exit 64
  fi
  case "${VERCEL_ENV:-}" in
    preview|production) ;;
    *)
      echo "ERROR: refusing IAMINA Web build for unknown Vercel environment" >&2
      exit 64
      ;;
  esac
  # Never inherit stale project flags, Firebase migration, loopback test entry,
  # or an API origin. No real credential admission or legacy DB construction.
  flutter build web --release --no-pub --no-web-resources-cdn \
    --dart-define=API_BASE_URL=https://iamina-dev-unrouted.invalid \
    --dart-define=IAMINA_D1_CUTOVER_CANDIDATE=true \
    --dart-define=IAMINA_D1_SYNTHETIC_ENTRY=false \
    --dart-define=IAMINA_D2_GUEST_CANDIDATE=true \
    --dart-define=ENABLE_FIREBASE_MIGRATION=false \
    --dart-define=IAMINA_REMOTE_ACCOUNT_ENROLLMENT=false \
    --dart-define=IAMINA_REMOTE_ACCOUNT_SIGN_IN=false \
    --dart-define=IAMINA_REMOTE_ACCOUNT_LOGIN_ENABLED=false \
    --dart-define=IAMINA_W01_SESSION_PROBE=false
  echo "DEV_GUEST_BUILD_PASS (static artifact only; no admission)"
  exit 0
fi

# Defensive normalization: some Vercel builds can inherit a legacy project-
# level API_BASE_URL ending in /api/v1. Flutter services append their own
# /api/v1 paths, so strip that suffix even when VERCEL_PROJECT_ID is absent.
if [ -n "${API_BASE_URL:-}" ]; then
  API_BASE_URL="${API_BASE_URL%/}"
  API_BASE_URL="${API_BASE_URL%/api/v1}"
fi

if [ -n "${API_BASE_URL:-}" ]; then
  if [ "$IAMINA_W01_SESSION_PROBE" = "true" ]; then
    echo "W01 ephemeral session-revocation diagnostic: PREVIEW ONLY"
    flutter test --no-pub --dart-define=IAMINA_W01_SESSION_PROBE=true \
      test/services/w01_revocation_probe_test.dart
  fi
  echo "Building IAMINA web with configured backend: $API_BASE_URL"
  flutter build web --release --no-pub --no-web-resources-cdn \
    --dart-define=API_BASE_URL="$API_BASE_URL" \
    --dart-define=IAMINA_REMOTE_ACCOUNT_ENROLLMENT="${IAMINA_REMOTE_ACCOUNT_ENROLLMENT:-false}" \
    --dart-define=IAMINA_REMOTE_ACCOUNT_SIGN_IN="${IAMINA_REMOTE_ACCOUNT_SIGN_IN:-false}" \
    --dart-define=IAMINA_REMOTE_ACCOUNT_LOGIN_ENABLED="${IAMINA_D2_PREVIEW_SAME_ORIGIN}" \
    --dart-define=IAMINA_W01_SESSION_PROBE="${IAMINA_W01_SESSION_PROBE:-false}"
else
  echo "Building IAMINA frontend-only demo: no API_BASE_URL configured"
  flutter build web --release --no-pub --no-web-resources-cdn --dart-define=IAMINA_OFFLINE_DEMO=true
fi

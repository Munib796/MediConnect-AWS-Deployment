#!/usr/bin/env bash

set -euo pipefail
set +x

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

PASSED=0
FAILED=0

# ==========================================
# MediConnect Deployment Script Validation
# ==========================================

run_test() {

    local description="$1"
    local expected="$2"

    shift 2

    local actual=0

    "$@" || actual=$?

    if [[ "$actual" -eq "$expected" ]]; then

        echo "[PASS] $description"

        PASSED=$((PASSED + 1))

    else

        echo "[FAIL] $description"

        echo "Expected exit code: $expected"

        echo "Actual exit code: $actual"

        FAILED=$((FAILED + 1))

    fi

}


# ==========================================
# 1. Bash syntax validation
# ==========================================

run_test "Common script syntax" 0 \
    bash -n "${SCRIPT_DIR}/common.sh"

run_test "Backend script syntax" 0 \
    bash -n "${SCRIPT_DIR}/deploy-backend.sh"

run_test "Frontend script syntax" 0 \
    bash -n "${SCRIPT_DIR}/deploy-frontend.sh"

run_test "Validation script syntax" 0 \
    bash -n "${SCRIPT_DIR}/validate-scripts.sh"


# ==========================================
# 2. Required argument validation
# ==========================================

run_test "Backend rejects missing image argument" 1 \
    bash "${SCRIPT_DIR}/deploy-backend.sh"

run_test "Frontend rejects missing image argument" 1 \
    bash "${SCRIPT_DIR}/deploy-frontend.sh"


# ==========================================
# 3. Image reference validation
# ==========================================

# Synthetic digest for format validation only.
# No image is downloaded during these tests.

DIGEST=$(printf 'a%.0s' {1..64})

BACKEND_IMAGE="ghcr.io/munib796/mediconnect-backend@sha256:${DIGEST}"

FRONTEND_IMAGE="ghcr.io/munib796/mediconnect-frontend@sha256:${DIGEST}"


run_test "Accept valid backend digest format" 0 \
    bash -c 'source "$1"; validate_image_reference backend "$2"' \
    _ "${SCRIPT_DIR}/common.sh" "$BACKEND_IMAGE"


run_test "Accept valid frontend digest format" 0 \
    bash -c 'source "$1"; validate_image_reference frontend "$2"' \
    _ "${SCRIPT_DIR}/common.sh" "$FRONTEND_IMAGE"


run_test "Reject mutable latest tag" 1 \
    bash -c 'source "$1"; validate_image_reference backend "$2"' \
    _ "${SCRIPT_DIR}/common.sh" \
    "ghcr.io/munib796/mediconnect-backend:latest"


run_test "Reject backend image for frontend deployment" 1 \
    bash -c 'source "$1"; validate_image_reference frontend "$2"' \
    _ "${SCRIPT_DIR}/common.sh" "$BACKEND_IMAGE"


run_test "Reject frontend image for backend deployment" 1 \
    bash -c 'source "$1"; validate_image_reference backend "$2"' \
    _ "${SCRIPT_DIR}/common.sh" "$FRONTEND_IMAGE"


run_test "Reject malformed digest" 1 \
    bash -c 'source "$1"; validate_image_reference backend "$2"' \
    _ "${SCRIPT_DIR}/common.sh" \
    "ghcr.io/munib796/mediconnect-backend@sha256:123456"


run_test "Reject unauthorized registry namespace" 1 \
    bash -c 'source "$1"; validate_image_reference backend "$2"' \
    _ "${SCRIPT_DIR}/common.sh" \
    "ghcr.io/another-user/mediconnect-backend@sha256:${DIGEST}"


run_test "Reject invalid application tier" 1 \
    bash -c 'source "$1"; validate_tier database' \
    _ "${SCRIPT_DIR}/common.sh"


# ==========================================
# 4. Final test results
# ==========================================

echo ""
echo "========================================"
echo "Deployment Script Validation Results"
echo "========================================"

echo "Passed: $PASSED"
echo "Failed: $FAILED"
echo "Total:  $((PASSED + FAILED))"

echo "========================================"

if [[ "$FAILED" -ne 0 ]]; then

    exit 1

fi

echo "All deployment script validation tests passed."
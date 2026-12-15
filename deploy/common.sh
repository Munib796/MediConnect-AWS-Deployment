#!/usr/bin/env bash

set -euo pipefail
set +x

# ==========================================
# MediConnect Shared Deployment Functions
# ==========================================

readonly AWS_REGION="ap-south-1"
readonly GHCR_REGISTRY="ghcr.io"
readonly GHCR_USERNAME="Munib796"
readonly GHCR_NAMESPACE="munib796"

readonly GHCR_PARAMETER="/mediconnect/production/ghcr/read-token"

readonly HEALTH_ATTEMPTS=15
readonly HEALTH_INTERVAL=2


# ==========================================
# 1. Logging functions
# ==========================================

log() {
    printf '[%s] [INFO] %s\n' \
        "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \
        "$*"
}


error() {
    printf '[%s] [ERROR] %s\n' \
        "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \
        "$*" >&2
}


die() {
    error "$*"
    exit 1
}


# ==========================================
# 2. Verify required privileges and tools
# ==========================================

require_root() {

    if [[ "$EUID" -ne 0 ]]; then
        die "Deployment must run with root privileges."
    fi

}


check_prerequisites() {

    local tool

    for tool in docker aws curl python3 flock mktemp; do

        if ! command -v "$tool" >/dev/null 2>&1; then
            die "Required command is unavailable: $tool"
        fi

    done

    docker info >/dev/null 2>&1 ||
        die "Docker daemon is unavailable."

    log "Deployment prerequisites verified."

}


# ==========================================
# 3. Validate application tier
# ==========================================

validate_tier() {

    case "${1:-}" in

        backend|frontend)
            return 0
            ;;

        *)
            die "Invalid application tier. Use backend or frontend."
            ;;

    esac

}


# ==========================================
# 4. Validate immutable image reference
# ==========================================

validate_image_reference() {

    local tier="$1"
    local image="$2"

    validate_tier "$tier"

    local prefix="${GHCR_REGISTRY}/${GHCR_NAMESPACE}/mediconnect-${tier}@sha256:"

    if [[ "$image" != "$prefix"* ]]; then

        die "Image must belong to the expected MediConnect package."

    fi

    local digest="${image#"$prefix"}"

    if [[ ! "$digest" =~ ^[a-f0-9]{64}$ ]]; then

        die "Invalid SHA-256 image digest."

    fi

    log "Immutable image reference verified."

}


# ==========================================
# 5. Prevent simultaneous deployments
# ==========================================

acquire_deployment_lock() {

    local tier="$1"

    validate_tier "$tier"

    local lock_file="/run/lock/mediconnect-${tier}.lock"

    mkdir -p /run/lock

    exec 9>"$lock_file"

    if ! flock -n 9; then

        die "Another ${tier} deployment is already running."

    fi

    log "Deployment lock acquired for ${tier}."

}


# ==========================================
# 6. Securely download Docker image
# ==========================================

pull_image() (

    set -euo pipefail
    set +x

    local tier="$1"
    local image="$2"

    validate_image_reference "$tier" "$image"

    # Restrict permissions on temporary files.

    umask 077

    local config_dir

    config_dir=$(mktemp -d /run/mediconnect-ghcr.XXXXXX)

    # Always remove temporary authentication files
    # when the subshell exits.

    cleanup_registry_credentials() {

        docker --config "$config_dir" \
            logout "$GHCR_REGISTRY" \
            >/dev/null 2>&1 || true

        rm -rf -- "$config_dir"

    }

    trap cleanup_registry_credentials EXIT

    trap 'exit 130' INT
    trap 'exit 143' TERM

    log "Retrieving encrypted GHCR credential."

    aws ssm get-parameter \
        --name "$GHCR_PARAMETER" \
        --region "$AWS_REGION" \
        --with-decryption \
        --query "Parameter.Value" \
        --output text \
        --no-cli-pager |
    docker --config "$config_dir" \
        login "$GHCR_REGISTRY" \
        --username "$GHCR_USERNAME" \
        --password-stdin

    log "Registry authentication successful."

    log "Pulling image: $image"

    docker --config "$config_dir" pull "$image"

    local platform

    platform=$(docker image inspect "$image" \
        --format '{{.Os}}/{{.Architecture}}')

    if [[ "$platform" != "linux/amd64" ]]; then

        die "Unexpected image platform: $platform"

    fi

    log "Image platform verified: $platform"

    log "Image downloaded successfully."

)


# ==========================================
# 7. Verify container is running
# ==========================================

container_is_running() {

    local container="$1"

    local status

    status=$(docker inspect \
        --format '{{.State.Running}}' \
        "$container" 2>/dev/null) || return 1

    [[ "$status" == "true" ]]

}


# ==========================================
# 8. Verify application health
# ==========================================

check_health() {

    local tier="$1"

    local api_url

    local container="mediconnect-${tier}"

    validate_tier "$tier"

    container_is_running "$container" || return 1

    if [[ "$tier" == "backend" ]]; then

        api_url="http://127.0.0.1:8000"

    else

        api_url="http://127.0.0.1/api"

        # Verify the frontend website itself.

        local http_status

        http_status=$(curl \
            --fail \
            --silent \
            --max-time 5 \
            --output /dev/null \
            --write-out '%{http_code}' \
            http://127.0.0.1/) || return 1

        [[ "$http_status" == "200" ]] || return 1

    fi

    # Verify FastAPI application response.

    curl \
        --fail \
        --silent \
        --max-time 5 \
        "${api_url}/" |
    python3 -c '
import json
import sys

data = json.load(sys.stdin)

sys.exit(
    0 if isinstance(data, dict)
    and data.get("status") == "MediConnect API is running"
    else 1
)
' >/dev/null 2>&1 || return 1

    # Verify database connectivity through the API.

    curl \
        --fail \
        --silent \
        --max-time 5 \
        "${api_url}/cities" |
    python3 -c '
import json
import sys

data = json.load(sys.stdin)

sys.exit(0 if isinstance(data, list) else 1)
' >/dev/null 2>&1 || return 1

    return 0

}


# ==========================================
# 9. Wait for application readiness
# ==========================================

wait_for_health() {

    local tier="$1"

    local attempt

    validate_tier "$tier"

    for ((attempt=1; attempt<=HEALTH_ATTEMPTS; attempt++)); do

        if check_health "$tier"; then

            log "${tier} health verification: PASSED."

            return 0

        fi

        log "Waiting for ${tier} health: attempt ${attempt}/${HEALTH_ATTEMPTS}"

        if (( attempt < HEALTH_ATTEMPTS )); then
            sleep "$HEALTH_INTERVAL"
        fi

    done

    error "${tier} health verification: FAILED."

    return 1

}
#!/usr/bin/env bash

set -euo pipefail
set +x

# ==========================================
# MediConnect Frontend Deployment
# ==========================================

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

source "${SCRIPT_DIR}/common.sh"

readonly TIER="frontend"
readonly CONTAINER_NAME="mediconnect-frontend"

readonly BACKEND_HOST="mediconnect-backend"
readonly BACKEND_PRIVATE_IP="10.0.11.137"

readonly DEPLOYMENT_ID="$(date -u '+%Y%m%dT%H%M%SZ')-$$"

readonly BACKUP_NAME="${CONTAINER_NAME}-previous-${DEPLOYMENT_ID}"

OLD_CONTAINER_ID=""
DEPLOYMENT_STARTED=false


# ==========================================
# 1. Validate command arguments
# ==========================================

if [[ "$#" -ne 1 ]]; then

    die "Usage: deploy-frontend.sh <immutable-image-reference>"

fi

readonly IMAGE="$1"


# ==========================================
# 2. Rollback function
# ==========================================

rollback_frontend() {

    error "Frontend deployment failed. Starting rollback."

    local current_id
    local current_name
    local deployment_label

    # Identify the replacement container.

    current_id=$(docker container inspect "$CONTAINER_NAME" \
        --format '{{.Id}}' 2>/dev/null || true)

    # Remove the replacement only if it belongs
    # to this deployment.

    if [[ -n "$current_id" && "$current_id" != "$OLD_CONTAINER_ID" ]]; then

        deployment_label=$(docker container inspect "$current_id" \
            --format '{{index .Config.Labels "com.mediconnect.deployment"}}') ||
            return 1

        if [[ "$deployment_label" != "$DEPLOYMENT_ID" ]]; then

            error "Unexpected container found. Manual recovery required."

            return 1

        fi

        log "Removing failed replacement container."

        docker rm -f "$current_id" || return 1

    fi

    # Locate the original container.

    current_name=$(docker container inspect "$OLD_CONTAINER_ID" \
        --format '{{.Name}}') || return 1

    current_name="${current_name#/}"

    # Restore its original name.

    if [[ "$current_name" != "$CONTAINER_NAME" ]]; then

        log "Restoring previous frontend container name."

        docker rename "$OLD_CONTAINER_ID" "$CONTAINER_NAME" ||
            return 1

    fi

    # Restart the previous container.

    if ! container_is_running "$CONTAINER_NAME"; then

        log "Starting previous frontend container."

        docker start "$OLD_CONTAINER_ID" || return 1

    fi

    # Verify that rollback restored the application.

    if wait_for_health "$TIER"; then

        log "Frontend rollback: SUCCESS"

        return 0

    fi

    error "Previous frontend failed health verification."

    return 1

}


# ==========================================
# 3. Handle unexpected deployment failures
# ==========================================

handle_exit() {

    local exit_code="$1"

    trap - EXIT INT TERM

    if [[ "$exit_code" -ne 0 && "$DEPLOYMENT_STARTED" == "true" ]]; then

        if rollback_frontend; then

            error "Deployment failed, but previous release was restored."

        else

            error "ROLLBACK FAILED. Manual recovery required."

        fi

    fi

    exit "$exit_code"

}


# ==========================================
# 4. Pre-deployment verification
# ==========================================

require_root

check_prerequisites

validate_image_reference "$TIER" "$IMAGE"

acquire_deployment_lock "$TIER"

log "========================================"

log "MediConnect Frontend Deployment"

log "Deployment ID: $DEPLOYMENT_ID"

log "Requested image: $IMAGE"

log "Backend address: $BACKEND_PRIVATE_IP"

log "========================================"


# Verify the existing frontend container.

container_is_running "$CONTAINER_NAME" ||
    die "Existing frontend container is not running."

OLD_CONTAINER_ID=$(docker container inspect "$CONTAINER_NAME" \
    --format '{{.Id}}')

OLD_IMAGE_ID=$(docker container inspect "$CONTAINER_NAME" \
    --format '{{.Image}}')

log "Existing container ID: $OLD_CONTAINER_ID"

log "Existing image ID: $OLD_IMAGE_ID"


# Verify existing backend hostname mapping.

EXPECTED_MAPPING="${BACKEND_HOST}:${BACKEND_PRIVATE_IP}"

CURRENT_MAPPINGS=$(docker container inspect "$CONTAINER_NAME" \
    --format '{{json .HostConfig.ExtraHosts}}')

if ! printf '%s' "$CURRENT_MAPPINGS" |
    python3 -c '
import json
import sys

mappings = json.load(sys.stdin) or []

sys.exit(0 if sys.argv[1] in mappings else 1)
' "$EXPECTED_MAPPING"; then

    die "Existing backend hostname mapping differs from expected configuration."

fi

log "Backend hostname mapping verified."


# Establish a healthy baseline.

wait_for_health "$TIER" ||
    die "Existing frontend is unhealthy. Deployment aborted."


# ==========================================
# 5. Download the requested image
# ==========================================

pull_image "$TIER" "$IMAGE"

NEW_IMAGE_ID=$(docker image inspect "$IMAGE" \
    --format '{{.Id}}')

log "Requested image ID: $NEW_IMAGE_ID"


# Avoid unnecessary replacement.

if [[ "$OLD_IMAGE_ID" == "$NEW_IMAGE_ID" ]]; then

    log "Requested image is already deployed."

    log "No container replacement required."

    exit 0

fi


# ==========================================
# 6. Enable rollback protection
# ==========================================

trap 'handle_exit $?' EXIT

trap 'exit 130' INT

trap 'exit 143' TERM

DEPLOYMENT_STARTED=true


# ==========================================
# 7. Preserve previous container
# ==========================================

log "Stopping existing frontend container."

docker stop --time 30 "$OLD_CONTAINER_ID"

log "Preserving previous container as: $BACKUP_NAME"

docker rename "$OLD_CONTAINER_ID" "$BACKUP_NAME"


# ==========================================
# 8. Start replacement container
# ==========================================

log "Starting replacement frontend container."

docker run -d \
    --name "$CONTAINER_NAME" \
    --label "com.mediconnect.deployment=${DEPLOYMENT_ID}" \
    --restart unless-stopped \
    --add-host "${BACKEND_HOST}:${BACKEND_PRIVATE_IP}" \
    --log-driver json-file \
    --log-opt max-size=10m \
    --log-opt max-file=3 \
    --publish 80:80 \
    --pull=never \
    "$IMAGE"


# ==========================================
# 9. Verify replacement container health
# ==========================================

log "Verifying newly deployed frontend."

if ! wait_for_health "$TIER"; then

    die "New frontend failed health verification."

fi


# ==========================================
# 10. Complete successful deployment
# ==========================================

DEPLOYMENT_STARTED=false

trap - EXIT INT TERM

log "========================================"

log "Frontend deployment: SUCCESS"

log "Active image: $IMAGE"

log "Previous container retained: $BACKUP_NAME"

log "========================================"
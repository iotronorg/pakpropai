#!/usr/bin/env bash
# Off-host copy of one backup file to an S3-compatible bucket (KI-127, owner decision 2026-11-30).
# AWS S3, Backblaze B2, Cloudflare R2, Wasabi or MinIO: anything with the S3 API.
#
# Wire it in <DEPLOY_DIR>/backup.env (backup.sh calls it for the dump and for its .sha256):
#   BACKUP_UPLOAD_CMD='"/srv/realtron/ops/upload_s3.sh" "$1"'
#   BACKUP_S3_BUCKET=realtron-backups
#   BACKUP_S3_CREDENTIALS_FILE=/srv/realtron/backup-s3.credentials   # mode 600, see below
#   BACKUP_S3_ENDPOINT=https://s3.eu-central-003.backblazeb2.com     # optional; empty = AWS S3
#   BACKUP_S3_PREFIX=production                                       # optional; default HOST_LABEL
#   AWS_CLI_IMAGE=amazon/aws-cli:2.22.35                              # optional; pinned default
#
# The credentials file is a docker --env-file (one KEY=value per line, no quotes):
#   AWS_ACCESS_KEY_ID=...   AWS_SECRET_ACCESS_KEY=...   AWS_DEFAULT_REGION=...
# Give the key write access to this bucket only, without delete, if the provider allows it.
#
# Layout: daily/<prefix>/<file>, and on the 1st of a month (UTC) also monthly/<prefix>/<file>.
# Retention is the bucket's lifecycle rules (ops/s3-lifecycle.json: daily 35 days, monthly 400 days),
# so this script never deletes anything. After each copy the object's size must match the file.
#
# The aws CLI runs from its pinned Docker image: nothing is installed on the server.
set -euo pipefail
LOG_TAG=upload-s3
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

file=${1:-}
[ -n "$file" ] || fail "usage: upload_s3.sh <file>"
[ -f "$file" ] || fail "no such file: $file"
[ -n "${BACKUP_S3_BUCKET:-}" ] || fail "BACKUP_S3_BUCKET is not set (docs/runbooks/backups.md)"
creds=${BACKUP_S3_CREDENTIALS_FILE:-}
[ -n "$creds" ] || fail "BACKUP_S3_CREDENTIALS_FILE is not set"
[ -f "$creds" ] || fail "BACKUP_S3_CREDENTIALS_FILE $creds does not exist"
mode=$(stat -c %a "$creds" 2>/dev/null || stat -f %Lp "$creds")
case "$mode" in
  400|600) ;;
  *) fail "BACKUP_S3_CREDENTIALS_FILE must be mode 600 or 400 (is $mode)" ;;
esac

prefix=${BACKUP_S3_PREFIX:-$HOST_LABEL}
image=${AWS_CLI_IMAGE:-amazon/aws-cli:2.22.35}
dir=$(cd "$(dirname "$file")" && pwd)
name=$(basename "$file")
size=$(wc -c < "$file" | tr -d ' ')
endpoint=()
[ -z "${BACKUP_S3_ENDPOINT:-}" ] || endpoint=(--endpoint-url "$BACKUP_S3_ENDPOINT")

aws() {
  docker run --rm --env-file "$creds" -v "$dir:/data:ro" "$image" "$@" ${endpoint[@]+"${endpoint[@]}"}
}

put() {
  local key=$1/$prefix/$name got
  aws s3 cp "/data/$name" "s3://$BACKUP_S3_BUCKET/$key" --only-show-errors --no-progress \
    || fail "upload of $name to s3://$BACKUP_S3_BUCKET/$key failed"
  got=$(aws s3api head-object --bucket "$BACKUP_S3_BUCKET" --key "$key" --query ContentLength --output text) \
    || fail "cannot read back s3://$BACKUP_S3_BUCKET/$key"
  [ "$got" = "$size" ] || fail "s3://$BACKUP_S3_BUCKET/$key has $got bytes, the file has $size"
  log "copied $name to s3://$BACKUP_S3_BUCKET/$key ($size bytes, verified)"
}

put daily
if [ "${BACKUP_S3_TODAY:-$(date -u +%d)}" = 01 ]; then
  put monthly
fi

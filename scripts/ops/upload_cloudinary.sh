#!/usr/bin/env bash
# Off-host copy of one backup file to Cloudinary (KI-127; owner decision 2026-12-12: Cloudinary instead
# of an S3 bucket). The files are already encrypted by backup.sh (gpg, AES-256); Cloudinary only stores
# them, as private ("authenticated") raw files that no public URL serves.
#
# Wire it in <DEPLOY_DIR>/backup.env (backup.sh calls it for the dump and for its .sha256):
#   BACKUP_UPLOAD_CMD='"/srv/realtron/ops/upload_cloudinary.sh" "$1"'
#   BACKUP_CLOUDINARY_CREDENTIALS_FILE=/srv/realtron/backup-cloudinary.credentials   # mode 600, see below
#   BACKUP_CLOUDINARY_FOLDER=realtron-backups      # optional; the top folder in the media library
#   BACKUP_CLOUDINARY_PREFIX=production            # optional; default HOST_LABEL
#   BACKUP_CLOUDINARY_CHUNK_MB=20                  # optional; upload piece size (Cloudinary: 5 MB minimum)
#
# The credentials file holds one line (Cloudinary console → API Keys; use a key for backups only):
#   CLOUDINARY_URL=cloudinary://<api key>:<api secret>@<cloud name>
# The secret never leaves this machine and is never passed on a command line: requests are signed.
#
# Layout: <folder>/daily/<prefix>/<file>, and on the 1st of a month (UTC) also <folder>/monthly/<prefix>/<file>.
# Cloudinary has no lifecycle rules: this script never deletes, so old copies stay until removed by hand
# (docs/runbooks/backups.md, "Cloudinary"). Cloudinary's largest raw file depends on the plan: check the
# dump size against it. After each copy the size Cloudinary reports must match the file.
#
# Fetching a copy back (disaster recovery or a drill on another machine):
#   upload_cloudinary.sh --download <public id> <output file>
set -euo pipefail
LOG_TAG=upload-cloudinary
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

creds=${BACKUP_CLOUDINARY_CREDENTIALS_FILE:-}
[ -n "$creds" ] || fail "BACKUP_CLOUDINARY_CREDENTIALS_FILE is not set (docs/runbooks/backups.md)"
[ -f "$creds" ] || fail "BACKUP_CLOUDINARY_CREDENTIALS_FILE $creds does not exist"
mode=$(stat -c %a "$creds" 2>/dev/null || stat -f %Lp "$creds")
case "$mode" in
  400|600) ;;
  *) fail "BACKUP_CLOUDINARY_CREDENTIALS_FILE must be mode 600 or 400 (is $mode)" ;;
esac
cloud_url=$(sed -n 's/^CLOUDINARY_URL=//p' "$creds" | head -n 1)
re='^cloudinary://([^:/@]+):([^@]+)@([A-Za-z0-9_-]+)$'
[[ "$cloud_url" =~ $re ]] \
  || fail "the credentials file must hold CLOUDINARY_URL=cloudinary://<api key>:<api secret>@<cloud name>"
api_key=${BASH_REMATCH[1]}
api_secret=${BASH_REMATCH[2]}
cloud=${BASH_REMATCH[3]}
base=${CLOUDINARY_API_BASE:-https://api.cloudinary.com/v1_1}/$cloud/raw

# Cloudinary's request signature: SHA-1 of the sorted parameters followed by the secret.
# printf is a shell builtin, so the secret never appears in a process list.
sign() { printf '%s%s' "$1" "$api_secret" | sha1sum | cut -d ' ' -f 1; }
field() { sed -n "s/.*\"$1\":\"\{0,1\}\([^,\"}]*\).*/\1/p" | head -n 1; }

if [ "${1:-}" = "--download" ]; then
  public_id=${2:-}
  out=${3:-}
  [ -n "$public_id" ] && [ -n "$out" ] || fail "usage: upload_cloudinary.sh --download <public id> <output file>"
  ts=$(date -u +%s)
  sig=$(sign "public_id=$public_id&timestamp=$ts&type=authenticated")
  curl -sS --fail --max-time 3600 -G "$base/download" -o "$out" \
    --data-urlencode "public_id=$public_id" --data-urlencode "type=authenticated" \
    --data-urlencode "timestamp=$ts" --data-urlencode "api_key=$api_key" --data-urlencode "signature=$sig" \
    || fail "download of $public_id failed"
  log "downloaded $public_id to $out ($(wc -c < "$out" | tr -d ' ') bytes); check it against its .sha256"
  exit 0
fi

file=${1:-}
[ -n "$file" ] || fail "usage: upload_cloudinary.sh <file>"
[ -f "$file" ] || fail "no such file: $file"
folder=${BACKUP_CLOUDINARY_FOLDER:-realtron-backups}
prefix=${BACKUP_CLOUDINARY_PREFIX:-$HOST_LABEL}
chunk_mb=${BACKUP_CLOUDINARY_CHUNK_MB:-20}
[[ "$chunk_mb" =~ ^[0-9]+$ ]] && [ "$chunk_mb" -ge 5 ] || fail "BACKUP_CLOUDINARY_CHUNK_MB must be a whole number ≥ 5"
chunk=$((chunk_mb * 1024 * 1024))
name=$(basename "$file")
size=$(wc -c < "$file" | tr -d ' ')
[ "$size" -gt 0 ] || fail "$file is empty"

put() {
  local public_id=$folder/$1/$prefix/$name ts sig uid start=0 end i=0 resp got err
  ts=$(date -u +%s)
  sig=$(sign "overwrite=false&public_id=$public_id&timestamp=$ts&type=authenticated")
  uid="$(date -u +%s)-$$-$1"
  # One request per piece; Cloudinary joins them (its "chunked upload"). A small file is one piece.
  while [ "$start" -lt "$size" ]; do
    end=$((start + chunk - 1))
    [ "$end" -lt "$size" ] || end=$((size - 1))
    resp=$(dd if="$file" bs="$chunk" skip="$i" count=1 2>/dev/null \
      | curl -sS --max-time 1800 -X POST "$base/upload" \
          -H "X-Unique-Upload-Id: $uid" -H "Content-Range: bytes $start-$end/$size" \
          -F "file=@-;filename=$name" \
          --form-string "public_id=$public_id" --form-string "type=authenticated" \
          --form-string "overwrite=false" --form-string "timestamp=$ts" \
          --form-string "api_key=$api_key" --form-string "signature=$sig") \
      || fail "upload of $name to $public_id failed (bytes $start-$end)"
    err=$(printf '%s' "$resp" | sed -n 's/.*"error":{"message":"\([^"]*\)".*/\1/p')
    [ -z "$err" ] || fail "Cloudinary refused $name: $err"
    start=$((end + 1))
    i=$((i + 1))
  done
  got=$(printf '%s' "$resp" | field bytes)
  [ -n "$got" ] || fail "Cloudinary did not report the size of $public_id"
  [ "$got" = "$size" ] || fail "$public_id has $got bytes on Cloudinary, the file has $size"
  log "copied $name to cloudinary:$cloud/$public_id ($size bytes, verified)"
}

put daily
if [ "${BACKUP_CLOUDINARY_TODAY:-$(date -u +%d)}" = 01 ]; then
  put monthly
fi

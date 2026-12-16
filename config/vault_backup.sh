#!/usr/bin/env bash
# Snapshot the bot's config and state, and put it back on demand.
#
# Owner via main 2026-12-16: before anything changes the bot, take a backup, and be able to
# restore the last one - proven by actually restoring, not by the script existing. This is the
# safety layer the self-improvement work waits on.
#
# What is covered: config.yaml, state.db (+ its WAL/SHM), sessions/, memories/, cron/ - the
# things a bad change actually destroys. What is not: logs, the browser profile and the
# caches; they are either append-only evidence or rebuildable, and copying them would make
# every snapshot hundreds of megabytes.
#
# Usage:
#   vault_backup.sh backup [label]     snapshot now; label is appended to the directory name
#   vault_backup.sh list               newest first
#   vault_backup.sh restore [name]     restore that snapshot (default: the newest)
#   vault_backup.sh prune [keep]       keep the newest N snapshots (default 12)
set -u
HOME_DIR="${HERMES_HOME:-.hermes-memory}"
STORE="$HOME_DIR/backups/state"
ITEMS=(config.yaml state.db state.db-wal state.db-shm sessions memories cron)
TS=$(date -u +%Y%m%d-%H%M%S)

die() { echo "$1"; exit 1; }

snapshot() {
  local label="${1:-}" dir="$STORE/$TS${1:+-$1}"
  mkdir -p "$dir" || die "backup: cannot create $dir"
  local copied=0 missing=""
  for item in "${ITEMS[@]}"; do
    if [ -e "$HOME_DIR/$item" ]; then
      cp -a "$HOME_DIR/$item" "$dir/" || die "backup: copy failed for $item"
      copied=$((copied + 1))
    else
      missing="$missing $item"
    fi
  done
  [ "$copied" -gt 0 ] || die "backup: nothing to snapshot under $HOME_DIR"
  ( cd "$dir" && find . -type f ! -name MANIFEST.sha256 -print0 | sort -z \
      | xargs -0 -r sha256sum ) > "$dir/MANIFEST.sha256" 2>/dev/null
  local files bytes
  files=$(find "$dir" -type f | wc -l | tr -d ' ')
  bytes=$(du -sk "$dir" | awk '{print $1}')
  echo "backup: $(basename "$dir") items=$copied files=$files kb=$bytes${missing:+ missing:$missing}"
}

latest() {
  ls -1d "$STORE"/*/ 2>/dev/null | sort | tail -1 | sed 's:/$::'
}

case "${1:-}" in
  backup) snapshot "${2:-}" ;;
  list)
    [ -d "$STORE" ] || die "backup: no snapshots yet ($STORE)"
    ls -1d "$STORE"/*/ 2>/dev/null | sort -r | sed 's:/$::' | while read -r d; do
      echo "backup: $(basename "$d") files=$(find "$d" -type f | wc -l | tr -d ' ') kb=$(du -sk "$d" | awk '{print $1}')"
    done ;;
  restore)
    src="${2:-}"
    if [ -z "$src" ] || [ "$src" = "last" ]; then src=$(latest); fi
    [ -n "$src" ] && [ -d "$src" ] || src="$STORE/$src"
    [ -d "$src" ] || die "restore: no such snapshot: ${2:-last} (store=$STORE)"
    snapshot "pre-restore" >/dev/null
    restored=0
    for item in "${ITEMS[@]}"; do
      [ -e "$src/$item" ] || continue
      rm -rf "${HOME_DIR:?}/$item" || die "restore: cannot clear $item"
      cp -a "$src/$item" "$HOME_DIR/" || die "restore: copy failed for $item"
      restored=$((restored + 1))
    done
    [ "$restored" -gt 0 ] || die "restore: snapshot $(basename "$src") had nothing to restore"
    echo "restore: $(basename "$src") items=$restored" ;;
  prune)
    keep="${2:-12}"
    [ -d "$STORE" ] || die "backup: no snapshots to prune"
    ls -1d "$STORE"/*/ 2>/dev/null | sort -r | tail -n +$((keep + 1)) | while read -r d; do
      rm -rf "$d" && echo "backup: pruned $(basename "$d")"
    done ;;
  *) die "usage: vault_backup.sh backup [label] | list | restore [name|last] | prune [keep]" ;;
esac

#!/usr/bin/env bash
# unshare -m iso2.sh <資料dir> <記録dir> <CODEX_HOME> <cmd...>：資料だけを見せ、この実行の記録だけを外に残す
set -e
MAT=$1; REC=$2; CH=$3; shift 3
mount --make-rprivate /
mkdir -p /mnt/room /mnt/rec "$REC/codex-sessions" "$REC/claude-projects"
mount --bind "$MAT" /mnt/room; mount -o remount,ro,bind /mnt/room
mkdir -p "$CH/sessions"; mount --bind "$REC/codex-sessions" "$CH/sessions"
mkdir -p "$REC/sqlite"; mount --bind "$REC/sqlite" /mnt/rec; : > "$REC/empty"
for f in "$CH"/*.sqlite*; do [ -f "$f" ] && mount --bind "$REC/empty" "$f"; done
for d in "$CH/log" "$CH/shell_snapshots" "$CH/tmp"; do [ -d "$d" ] && mount -t tmpfs tmpfs "$d"; done
export CODEX_HOME="$CH" CODEX_SQLITE_HOME=/mnt/rec
for d in /root/.codex /root/.codex-acct*; do [ "$d" = "$CH" ] || mount -t tmpfs tmpfs "$d"; done
[ -d /root/.claude/projects ] && mount --bind "$REC/claude-projects" /root/.claude/projects
mount -t tmpfs tmpfs /home/user
mount -t tmpfs tmpfs /tmp/claude-0
cd /mnt/room && exec "$@"

#!/bin/sh
# disk_free.sh [PATH] [MIN_PCT]
# Prints the free-space percentage of the filesystem holding PATH (default .).
# Exit 0 when free >= MIN_PCT (default 0), 1 when below, 2 on error.
path=${1:-.}
min=${2:-0}
line=$(df -P "$path" 2>/dev/null | awk 'NR==2 {print $2, $4}') || exit 2
[ -n "$line" ] || { echo "disk_free: cannot read df for $path" >&2; exit 2; }
set -- $line
total=$1
avail=$2
[ "$total" -gt 0 ] 2>/dev/null || { echo "disk_free: bad df output" >&2; exit 2; }
pct=$(awk -v a="$avail" -v t="$total" 'BEGIN { printf "%.1f", (a * 100) / t }')
echo "$pct"
awk -v p="$pct" -v m="$min" 'BEGIN { exit !(p + 0 >= m + 0) }'

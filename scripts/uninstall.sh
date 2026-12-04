#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
purge=0
yes=0
dry=0
discard=0
for arg in "$@"; do
  case "$arg" in
    --purge) purge=1 ;;
    --yes) yes=1 ;;
    --dry-run) dry=1 ;;
    --discard-pending) discard=1 ;;
    -h|--help)
      echo 'Usage: bash scripts/uninstall.sh [--purge [--yes] [--discard-pending]] [--dry-run]'
      echo 'Default removes user service only. Purge also removes local bot code/config/queue/logs.'
      echo 'Dry run previews targets; purge refuses protected paths and unfinished work unless explicitly discarded.'
      exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done
[[ "$(id -u)" -ne 0 ]] || { echo 'Run as original ordinary user, never sudo/root.' >&2; exit 1; }
[[ "$purge" -eq 1 || ( "$yes" -eq 0 && "$discard" -eq 0 ) ]] || { echo "--yes and --discard-pending require --purge." >&2; exit 2; }
repo="$HOME/apps/tdl-bot"
config="$HOME/.config/tdl-bot"
state="$HOME/.local/state/tdl-bot"
units="$HOME/.config/systemd/user"
unit="$units/tdl-bot.service"
for path in "$repo" "$config" "$state" "$units" "$unit"; do
  while [[ "$path" != / ]]; do
    [[ ! -L "$path" ]] || { echo "Refusing symlinked path $path" >&2; exit 1; }
    path=$(dirname -- "$path")
  done
done
check_purge() {
  if [[ "$discard" -eq 1 ]]; then
    /usr/bin/python3 "$repo/scripts/deploy_check.py" purge --discard-pending
  else
    /usr/bin/python3 "$repo/scripts/deploy_check.py" purge
  fi
}
printf 'Service unit: %s\n' "$unit"
if [[ "$purge" -eq 1 ]]; then
  printf 'Purge targets:\n  %s\n  %s\n  %s\n  %s\n' "$repo" "$config" "$state" "$unit.backup.*"
  check_purge
fi
command -v systemctl >/dev/null || { echo 'systemctl unavailable; cannot verify service.' >&2; exit 1; }
manager_env=$(systemctl --user show-environment)
if [[ "$purge" -eq 1 ]]; then
  if printf '%s\n' "$manager_env" | grep -Eq '^(TDL_BOT_MEDIA_DIR|TDL_BOT_REQUIRED_MOUNT)='; then
    echo "Manager-level media overrides detected; resolve them before purge." >&2; exit 1
  fi
  dropins=$(systemctl --user show tdl-bot.service --property=DropInPaths --value)
  [[ -z "$dropins" ]] || { echo "Custom service drop-ins detected; review them before purge." >&2; exit 1; }
fi
unset manager_env
if [[ "$dry" -eq 1 ]]; then
  echo 'Dry run: no service changes or deletions performed.'
  exit 0
fi
if [[ "$purge" -eq 1 && "$yes" -ne 1 ]]; then
  [[ -t 0 ]] || { echo 'Noninteractive purge requires --purge --yes.' >&2; exit 1; }
  echo 'Purge destroys local tdl-bot code, Bot token, allowed user ID, settings, SQLite queue and logs:'
  printf '  %s\n' "$repo" "$config" "$state"
  echo 'Downloaded media and the separate tdl login are untouched.'
  read -r -p 'Type DELETE tdl-bot to confirm: ' response
  [[ "$response" == 'DELETE tdl-bot' ]] || { echo 'Cancelled, nothing removed.'; exit 1; }
fi
service=tdl-bot.service
load=$(systemctl --user show "$service" --property=LoadState --value)
group=$(systemctl --user show "$service" --property=ControlGroup --value)
if [[ "$load" != not-found ]]; then
  systemctl --user stop "$service"
  systemctl --user disable "$service"
fi
verify_stopped() {
  local active main control
  active=$(systemctl --user show "$service" --property=ActiveState --value)
  main=$(systemctl --user show "$service" --property=MainPID --value)
  control=$(systemctl --user show "$service" --property=ControlPID --value)
  [[ "$active" == inactive || "$active" == failed ]] && [[ "$main" == 0 && "$control" == 0 ]] || {
    echo 'Cannot confirm service stopped; refusing deletion.' >&2; exit 1;
  }
  if [[ -n "$group" && -d "/sys/fs/cgroup$group" ]]; then
    grep -qx 'populated 0' "/sys/fs/cgroup$group/cgroup.events" || {
      echo 'Cannot confirm service cgroup empty; refusing deletion.' >&2; exit 1;
    }
  fi
}
verify_stopped
if [[ "$purge" -eq 1 ]]; then check_purge; fi
rm -f -- "$unit"
systemctl --user daemon-reload
systemctl --user reset-failed "$service" 2>/dev/null || true
echo 'Stopped and removed tdl-bot user service.'
if [[ "$purge" -eq 1 ]]; then
  verify_stopped
  check_purge
  cd "$HOME"
  rm -rf --one-file-system -- "$repo" "$config" "$state"
  for backup in "$units"/tdl-bot.service.backup.*; do
    if [[ ! -L "$backup" && -f "$backup" ]]; then rm -f -- "$backup"; fi
  done
  echo 'Removed local code, bot config, SQLite queue and logs.'
else
  echo 'Preserved code, secrets, queue, logs and tdl session for reinstall.'
fi
echo 'Unchanged: downloaded media, tdl binary/login, Throne, tg-auto, QingLong, system packages, linger, GitHub and journal.'

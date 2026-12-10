#!/bin/bash
# Swarm Watch EMERGENCY STOP — kills swarm workers on this Mac and raises the STOPPED flag.
# The flag is a HARD HALT: every swarm agent checks it before any launch/respawn
# and stands down when it exists. Juno clears it (rm ~/swarm-watch/STOPPED)
# only on Duckets' word.
DRY=0; [ "$1" = "--dry" ] && DRY=1
echo "== swarm stop $(date) dry=$DRY =="
kill_pat() {
  local pat="$1" pids
  pids=$(pgrep -f "$pat" 2>/dev/null)
  if [ -n "$pids" ]; then
    echo "pattern [$pat] -> pids: $(echo $pids | tr '\n' ' ')"
    [ "$DRY" = "0" ] && kill $pids 2>/dev/null
  else
    echo "pattern [$pat] -> none"
  fi
}
kill_pat "codex exec"
kill_pat "local/bin/muse"
kill_pat "dist/cli.js acp"
kill_pat "grok-local"
kill_pat "build_v4"
kill_pat "build_minicpm5"
kill_pat "run-ember"
kill_pat "acp_driver"
kill_pat "qwen_screen"
kill_pat "qwen-lane-driver"
kill_pat "screen_runner"
for label in $(launchctl list 2>/dev/null | awk '{print $3}' | grep -E '^com\.duckets\.(lane|codex|swarm|minicpm)'); do
  echo "launchagent $label"
  [ "$DRY" = "0" ] && launchctl bootout "gui/501/$label" 2>/dev/null
done
if [ "$DRY" = "0" ]; then
  date "+%Y-%m-%d %H:%M:%S %Z" > "$HOME/swarm-watch/STOPPED"
  echo "STOPPED flag raised"
fi
echo "== done =="

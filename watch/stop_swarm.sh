#!/bin/bash
# Swarm EMERGENCY STOP — one kill list, one source of truth.
#
# Kills the swarm's lane workers AND the harness families themselves,
# whether or not a swarm mission spawned them:
#   codex (every codex process) · Muse CLI (~/.local/bin/muse + its tree)
#   grok + grok-local · mcode-local / minimax-code (node dist/cli.js, incl.
#   ACP mode) · ACP drivers · lane/build drivers · the Hermes GATEWAY
#   (Hermes is a co-orchestrator — a stop that leaves it alive is not a stop)
# Then boots out the swarm LaunchAgents and raises ~/swarm-watch/STOPPED,
# the HARD HALT every swarm agent checks before any launch/respawn.
# Juno clears the flag (rm ~/swarm-watch/STOPPED) only on Duckets' word.
#
# Matching is done on a `ps` snapshot (pid/ppid/command), never pgrep -f:
# on this Mac pgrep -f also matches exec-time argv strings that ps does
# not show, which produced phantom matches (e.g. npm MCP servers matching
# "grok"/"codex"). Roots are pattern-matched on the snapshot, then their
# whole process trees are taken: TERM, a second pass for spawn races,
# then KILL for survivors of the matched set.
#
# NEVER killed — hard guards, checked before every pattern:
#   LM Studio + its engines/models · Muse.app · the Hermes desktop app ·
#   the Hermes :9119 dashboard backends · sshd · Tailscale · Terminal ·
#   the Swarm Watch server (robin_server.py) · this script itself.
#
# Usage: stop_swarm.sh [--dry-run|--dry]
#   Dry run prints every process/agent it WOULD kill, kills nothing,
#   and writes no STOPPED flag.

DRY=0
case "$1" in --dry-run|--dry) DRY=1 ;; esac
SELF=$$
TMP=$(mktemp -d /tmp/swarm-stop.XXXXXX) || exit 1
trap 'rm -rf "$TMP"' EXIT

echo "== swarm emergency stop $(date) dry=$DRY =="
[ "$DRY" = "1" ] && echo "(dry run — nothing will be killed, no STOPPED flag written)"

# match <snapshot> <kill-out> <guard-out>
#   kill-out:  pid<TAB>family|tree-child<TAB>cmd (truncated to 150 chars)
#   guard-out: pid<TAB>guard-reason<TAB>would-be family<TAB>cmd
match() {
  awk -v self="$SELF" -v killout="$2" -v guardout="$3" '
    function fam(c) {
      if (index(c, "bin/hermes gateway run")) return "hermes-gateway"
      if (index(c, "process_supervisor.sh"))  return "hermes-gateway"
      if (index(c, "codex exec") || index(c, "/bin/codex ") || index(c, "/codex/codex ") || index(c, "codex.js ") || c ~ /\/bin\/codex$/ || c ~ /\/codex\/codex$/) return "codex"
      if (index(c, "local/bin/muse")) return "muse-cli"
      if (index(c, "grok-local") || index(c, "/.grok/bin/") || index(c, "/bin/grok ") || c ~ /\/bin\/grok$/) return "grok"
      if (index(c, "dist/cli.js") || index(c, "minimax-code")) return "mcode-local"
      if (index(c, "acp_driver")) return "acp-driver"
      if (index(c, "build_v4") || index(c, "build_minicpm5") || index(c, "run-ember") || index(c, "qwen_screen") || index(c, "qwen-lane-driver") || index(c, "screen_runner") || index(c, "driver2.py")) return "lane-driver"
      return ""
    }
    function guard(c) {
      if (index(c, "/Applications/LM Studio.app") || index(c, ".lmstudio/")) return "LM Studio"
      if (index(c, "/Applications/Muse.app")) return "Muse.app"
      if (index(c, "/Applications/Hermes.app")) return "Hermes desktop app"
      if (index(c, "dashboard --port 9119")) return "Hermes dashboard (:9119)"
      if (index(c, "sshd")) return "sshd"
      if (index(c, "Tailscale") || index(c, "io.tailscale")) return "Tailscale"
      if (index(c, "/Applications/Terminal.app")) return "Terminal"
      if (index(c, "robin_server.py")) return "Swarm Watch server"
      if (index(c, "stop_swarm.sh")) return "this script"
      return ""
    }
    {
      pid = $1 + 0; ppid = $2 + 0
      cmd = $0; sub(/^[ \t]*[0-9]+[ \t]+[0-9]+[ \t]+/, "", cmd)
      PP[pid] = ppid; CMD[pid] = cmd
    }
    END {
      for (p in CMD) {
        if (p == 1 || p == self) continue
        f = fam(CMD[p]); g = guard(CMD[p])
        if (f != "" && g != "") { printf "%d\t%s\t%s\t%s\n", p, g, f, substr(CMD[p], 1, 150) > guardout; continue }
        if (f != "" && g == "") KSET[p] = f
      }
      do {
        changed = 0
        for (p in CMD) {
          if ((p in KSET) || p == 1 || p == self) continue
          if ((PP[p] in KSET) && guard(CMD[p]) == "") { KSET[p] = "tree-child"; changed = 1 }
        }
      } while (changed)
      for (p in KSET) printf "%d\t%s\t%s\n", p, KSET[p], substr(CMD[p], 1, 150) > killout
    }
  ' "$1"
}

show_matches() {
  # $1 = kill file, $2 = guard file
  if [ -s "$1" ]; then
    sort -n "$1" | while IFS="$(printf '\t')" read -r pid label cmd; do
      if [ "$DRY" = "1" ]; then echo "WOULD KILL pid $pid [$label] $cmd"; else echo "kill pid $pid [$label] $cmd"; fi
    done
  else
    echo "(no processes matched)"
  fi
  if [ -s "$2" ]; then
    echo "-- guarded: matched a family pattern but protected, NOT killed --"
    sort -n "$2" | while IFS="$(printf '\t')" read -r pid why f cmd; do
      echo "guard pid $pid [$why; family would be $f] $cmd"
    done
  fi
}

ps -axo pid=,ppid=,command= -ww > "$TMP/ps1.txt"
match "$TMP/ps1.txt" "$TMP/kill1.txt" "$TMP/guard1.txt"
echo "-- matched processes --"
show_matches "$TMP/kill1.txt" "$TMP/guard1.txt"

if [ "$DRY" = "0" ]; then
  cut -f1 "$TMP/kill1.txt" 2>/dev/null | sort -un > "$TMP/targets.txt"
  # pass 1: TERM the matched roots + trees
  while read -r pid; do kill -TERM "$pid" 2>/dev/null; done < "$TMP/targets.txt"
  sleep 2
  # pass 2: re-match (catches spawn races) + previous targets still alive
  ps -axo pid=,ppid=,command= -ww > "$TMP/ps2.txt"
  match "$TMP/ps2.txt" "$TMP/kill2.txt" "$TMP/guard2.txt"
  cut -f1 "$TMP/kill2.txt" 2>/dev/null | sort -un > "$TMP/fresh2.txt"
  awk '{print $1}' "$TMP/ps2.txt" | sort -un > "$TMP/alive2.txt"
  comm -12 "$TMP/targets.txt" "$TMP/alive2.txt" > "$TMP/still2.txt"
  cat "$TMP/fresh2.txt" "$TMP/still2.txt" | sort -un > "$TMP/targets2.txt"
  while read -r pid; do kill -TERM "$pid" 2>/dev/null; done < "$TMP/targets2.txt"
  sleep 1
  # pass 3: KILL survivors of the matched set
  ps -axo pid=,ppid=,command= -ww > "$TMP/ps3.txt"
  match "$TMP/ps3.txt" "$TMP/kill3.txt" "$TMP/guard3.txt"
  cut -f1 "$TMP/kill3.txt" 2>/dev/null | sort -un > "$TMP/fresh3.txt"
  awk '{print $1}' "$TMP/ps3.txt" | sort -un > "$TMP/alive3.txt"
  cat "$TMP/targets.txt" "$TMP/targets2.txt" | sort -un > "$TMP/alltargets.txt"
  comm -12 "$TMP/alltargets.txt" "$TMP/alive3.txt" > "$TMP/still3.txt"
  cat "$TMP/fresh3.txt" "$TMP/still3.txt" | sort -un > "$TMP/targets3.txt"
  while read -r pid; do kill -KILL "$pid" 2>/dev/null; done < "$TMP/targets3.txt"
  echo "killed $(cat "$TMP/targets.txt" "$TMP/targets2.txt" "$TMP/targets3.txt" | sort -un | wc -l | tr -d ' ') processes (TERM x2 passes, KILL survivors)"
fi

echo "-- swarm LaunchAgents --"
AGENTS=$(launchctl list 2>/dev/null | awk '{print $3}' | grep -E '^com\.duckets\.(lane|codex|swarm|minicpm)' || true)
if [ -n "$AGENTS" ]; then
  for label in $AGENTS; do
    if [ "$DRY" = "1" ]; then
      echo "WOULD bootout gui/$(id -u)/$label"
    else
      echo "bootout gui/$(id -u)/$label"
      launchctl bootout "gui/$(id -u)/$label" 2>/dev/null
    fi
  done
else
  echo "(none)"
fi

if [ "$DRY" = "0" ]; then
  date "+%Y-%m-%d %H:%M:%S %Z" > "$HOME/swarm-watch/STOPPED"
  echo "STOPPED flag raised: ~/swarm-watch/STOPPED"
else
  echo "dry run complete — nothing killed, no STOPPED flag written"
fi
echo "== done =="

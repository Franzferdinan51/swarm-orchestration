#!/bin/bash
# JUNO-SIDE EMERGENCY STOP for the dataset certification swarm.
# Runs the Mac stop script (kills Codex/Muse/Qwen/build workers + lane
# LaunchAgents, raises ~/swarm-watch/STOPPED), then verifies the Mac is quiet.
# Juno must ALSO close the VM subagents (builder, M4, Qwen lanes, ACP agent)
# with subagent.close in the same minute — agents are under a standing order
# to check the STOPPED flag before any launch/respawn and stand down.
# Clear only on Duckets' word: mac-ssh "rm ~/swarm-watch/STOPPED"
echo "== Juno emergency stop $(date) =="
~/bin/mac-ssh "bash ~/swarm-watch/stop_swarm.sh"
echo "--- verify (counts should fall to 0) ---"
sleep 3
~/bin/mac-ssh "echo grok-local: \$(pgrep -f grok-local | wc -l); echo codex: \$(pgrep -f 'codex exec' | wc -l); echo muse-cli: \$(pgrep -f 'local/bin/muse' | wc -l); echo flag: \$(cat ~/swarm-watch/STOPPED 2>/dev/null || echo MISSING)"

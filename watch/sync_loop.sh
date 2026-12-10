#!/bin/bash
# Push the live /api/swarm JSON to the Mac every 15s.
# Guards learned 2026-12-10: (1) a hung ssh froze this loop silently at ~16:33 —
# every step is timeout-guarded now; (2) an empty curl during a server restart
# blanked the Mac's copy — only validated, non-empty JSON is ever pushed.
while true; do
  payload=$(curl -s --max-time 10 http://127.0.0.1:8790/api/swarm)
  if [ -n "$payload" ] && printf '%s' "$payload" | python3 -c "import json,sys; json.load(sys.stdin)" 2>/dev/null; then
    printf '%s' "$payload" | timeout 20 ~/bin/mac-ssh 'cat > ~/swarm-watch/swarm.json.tmp && mv ~/swarm-watch/swarm.json.tmp ~/swarm-watch/swarm.json' 2>/dev/null
  fi
  sleep 15
done

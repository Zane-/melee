#!/bin/sh
# The whole of check 2 and the long run (foxpilot-chain.service). Started
# again after anything, it goes on: a run tested is not run again, training
# goes on from its last checkpoint. logs/chain.log; logs/chain.status ends
# as DONE or FAILED WHY.
cd "$HOME/melee-training" || exit 1
PY="$HOME/Games/Melee/slippi-ai/venv/bin/python -I"
T=$(dirname "$(readlink -f "$0")")
S=logs/chain.status
say() { echo "$(date '+%F %T') $*"; }
end() { echo "$*" > $S; say "$*"; }
echo RUNNING > $S
# the first two runs were started as a job of their own: let it finish
while systemctl --user -q is-active foxpilot-check2.service; do sleep 10; done
for s in v3 scratch; do
  [ -e checks/check-$s.json ] && continue
  say "training check-$s"
  $PY "$T/train.py" check-$s --start $s --hours 2 --save 10 --eval 10 ||
    { end "FAILED training check-$s"; exit 1; }
  say "testing check-$s"
  $PY "$T/check2.py" check-$s || { end "FAILED testing check-$s"; exit 1; }
done
$PY "$T/decide.py"; r=$?
[ $r = 4 ] && { end "FAILED check 2: neither run passed"; exit 0; }
[ $r = 0 ] || { end "FAILED deciding"; exit 1; }
# hours count the run's first 2: 23.5 more, so the clock stays under 24
say "the long run starts, or goes on"
$PY "$T/train.py" long --hours 25.5 --save 15 --eval 15 ||
  { end "FAILED the long run"; exit 1; }
end DONE

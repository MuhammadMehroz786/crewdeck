#!/bin/zsh
# Start (or restart) the Crewdeck page.
# CTL_MASTER=<session id> is required: it marks the session that runs the controller, which the page must never move.
cd "$(dirname "$0")"
if [[ -z "$CTL_MASTER" ]]; then echo "Set CTL_MASTER to the controlling session's id first." >&2; exit 1; fi
umask 077
if [[ -f server.pid ]] && ps -p "$(cat server.pid)" -o command= | grep -q "server.py"; then
  kill "$(cat server.pid)"
  for i in 1 2 3 4 5 6 7 8 9 10; do ps -p "$(cat server.pid)" >/dev/null || break; sleep 0.5; done
fi
rm -f server.out
python3 -c "import ctl; ctl.write_settings()"
nohup python3 server.py > server.out 2>&1 &
echo $! > server.pid
sleep 1
if ! head -1 server.out | grep -q '^http'; then echo "The server did not start:"; cat server.out; exit 1; fi
echo "Started. The sign-in link is the first line of server.out."

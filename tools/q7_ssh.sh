#!/bin/sh
# SSH to the robot as root with the stored password (never shown, never on a command line).
#   q7_ssh.sh [command...]
# Q7_HOST is the robot's address; Q7_JUMP (optional) an ssh host to go through. Both come from the
# environment, else from ~/.config/roborock-q7b/q7.env (KEY=value lines).
# The robot runs OpenSSH 5.6, so the old RSA host key and key exchange are allowed for this host only.
BASE="$HOME/.config/roborock-q7b"
q7_setting() { sed -n "s/^$1=//p" "$BASE/q7.env" 2>/dev/null | tail -1; }
HOST="${Q7_HOST:-$(q7_setting Q7_HOST)}"
JUMP="${Q7_JUMP-$(q7_setting Q7_JUMP)}"
[ -n "$HOST" ] || { echo "q7_ssh.sh: set Q7_HOST, or Q7_HOST=<address> in $BASE/q7.env" >&2; exit 2; }
SSH_ASKPASS="$BASE/tools/q7_askpass.sh"
SSH_ASKPASS_REQUIRE=force
export SSH_ASKPASS SSH_ASKPASS_REQUIRE
exec ssh -F /dev/null \
  -o HostKeyAlgorithms=ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa \
  -o KexAlgorithms=+diffie-hellman-group14-sha1,diffie-hellman-group-exchange-sha1,diffie-hellman-group1-sha1 \
  -o MACs=+hmac-sha1 \
  -o UserKnownHostsFile="$BASE/known_hosts" -o StrictHostKeyChecking=yes -o HostKeyAlias=q7b \
  -o PreferredAuthentications=password,keyboard-interactive -o PubkeyAuthentication=no \
  -o NumberOfPasswordPrompts=1 -o ConnectTimeout=8 -o ServerAliveInterval=10 \
  ${JUMP:+-o ProxyCommand="ssh -W %h:%p $JUMP"} \
  root@"$HOST" "$@" </dev/null

#!/bin/sh
# ProxyCommand for `ssh q7b` (ssh/q7b.ssh_config). The robot's /root is read-only and is replaced by
# /userdata/root_home (which holds authorized_keys) through a bind mount that a robot reboot drops.
# So: if the key is refused, restore the mount once with the stored password, then connect.
# Q7_JUMP (environment, else ~/.config/roborock-q7b/q7.env) names an ssh host to go through when
# this machine cannot reach the robot's network directly.
HOST="$1"; PORT="$2"
BASE="$HOME/.config/roborock-q7b"
JUMP="${Q7_JUMP-$(sed -n 's/^Q7_JUMP=//p' "$BASE/q7.env" 2>/dev/null | tail -1)}"
if ! ssh -F /dev/null \
    -o HostKeyAlgorithms=ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa \
    -o KexAlgorithms=+diffie-hellman-group14-sha1,diffie-hellman-group1-sha1 -o MACs=+hmac-sha1 \
    -o UserKnownHostsFile="$BASE/known_hosts" -o StrictHostKeyChecking=yes -o HostKeyAlias=q7b \
    -o BatchMode=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes \
    -i "$BASE/id_rsa_root" -o ConnectTimeout=8 ${JUMP:+-o ProxyCommand="ssh -W %h:%p $JUMP"} \
    root@"$HOST" true </dev/null >/dev/null 2>&1; then
  Q7_HOST="$HOST" Q7_JUMP="$JUMP" "$BASE/tools/q7_ssh.sh" \
    'grep -q " /root " /proc/mounts || mount -o bind /userdata/root_home /root' >/dev/null 2>&1
fi
[ -n "$JUMP" ] && exec ssh -W "$HOST:$PORT" "$JUMP"
exec nc "$HOST" "$PORT"

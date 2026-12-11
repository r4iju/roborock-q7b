#!/bin/sh
H=/userdata/q7hook
L=$H/boot.log
if [ -f $L ] && [ "$(wc -c < $L)" -gt 65536 ]; then mv $L $L.old; fi
exec >> $L 2>&1
echo "== q7hook start, uptime $(cut -d' ' -f1 /proc/uptime)"
if grep -q ' /root ' /proc/mounts; then
    echo "root_home already mounted"
elif mount -o bind /userdata/root_home /root; then
    echo "root_home mounted"
fi
for f in $H/start.d/*.sh; do
    [ -x "$f" ] && { echo "run $f"; "$f"; }
done
echo "== q7hook done"

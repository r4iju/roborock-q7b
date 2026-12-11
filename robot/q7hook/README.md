# q7hook: our code at boot, no flash write

Runs our code at every boot without writing to flash, by using a debug
switch the stock init scripts already honour.

How it runs: `/userdata/sys_debug_mode` makes `S88scinit` bind-mount
`/userdata/debug_dir/oem` over `/oem` (it copies all of `/oem` there first,
45.8 MB, but only if that folder is missing). `S90robotManage.sh` then
starts our `Monitor` (this folder), which unmounts that again, starts
`start.sh` in the background and execs the stock `/oem/bin/Monitor`.

| Robot path | Source |
| --- | --- |
| `/userdata/debug_dir/oem/bin/Monitor` | `Monitor` |
| `/userdata/q7hook/start.sh` | `start.sh` |
| `/userdata/debug_dir/oem/bin/watchdog` | copy of stock `/oem/bin/watchdog` |
| `/userdata/debug_dir/oem/sysconf/` | copy of stock `/oem/sysconf/`, with `logServer.ini` `mode = 0` (no log upload) |

`start.sh` mounts `/userdata/root_home` over `/root` (SSH key login after a
reboot), then runs every executable `/userdata/q7hook/start.d/*.sh`. Log:
`/userdata/q7hook/boot.log`.

## Install

Needs `ssh q7b` working (main README, step 6). Run from the repository root,
with the robot off the dock.

```sh
# the flag and the folder must not exist yet; check free space
ssh q7b 'test ! -e /userdata/sys_debug_mode && test ! -e /userdata/debug_dir && df /userdata'

# the small /oem stand-in: copies of the stock sysconf and watchdog, plus our files
ssh q7b 'mkdir -p /userdata/debug_dir/oem/bin /userdata/q7hook/start.d &&
  cp -a /oem/sysconf /userdata/debug_dir/oem/ && cp -a /oem/bin/watchdog /userdata/debug_dir/oem/bin/'
ssh q7b 'cat > /userdata/debug_dir/oem/bin/Monitor && chmod 755 /userdata/debug_dir/oem/bin/Monitor' < robot/q7hook/Monitor
ssh q7b 'cat > /userdata/q7hook/start.sh && chmod 755 /userdata/q7hook/start.sh' < robot/q7hook/start.sh
ssh q7b 'sh -n /userdata/debug_dir/oem/bin/Monitor && sh -n /userdata/q7hook/start.sh && echo syntax-ok'

# optional: no vendor log upload
ssh q7b 'sed -i "s/^mode\([[:space:]]*\)=\([[:space:]]*\)1/mode\1=\20/" /userdata/debug_dir/oem/sysconf/logServer.ini'

# arm it and reboot once
ssh q7b 'touch /userdata/sys_debug_mode && sync && reboot'
```

After the reboot, check:

```sh
ssh q7b 'cat /userdata/q7hook/boot.log; grep -E " /oem | /root " /proc/mounts;
  ps w | grep -E "Monitor|everest|systemApp|rriot|watchdog" | grep -v grep'
```

Expected: `root_home mounted` in the log, `/root` mounted but `/oem` not,
and `Monitor`, `everest-server`, `systemApp`, `rriot_client` and `watchdog`
running. If `Monitor` fails, the vendor app does not start but Wi-Fi and SSH
stay up, so you can undo.

## Use and undo

- Add your own boot scripts as executable `/userdata/q7hook/start.d/*.sh`.
- Skip our payload but keep the hook: `touch /userdata/q7hook/disable`.
- Remove: `rm /userdata/sys_debug_mode && sync && reboot`, and only then
  `rm -rf /userdata/debug_dir /userdata/q7hook`. Removing the folder while the
  flag exists makes the next boot copy all 45.8 MB of `/oem` into `/userdata`.
- After editing `Monitor` or `start.sh` here, copy it with
  `ssh q7b 'cat > <robot path>' < <file>` and check it with `sh -n`.

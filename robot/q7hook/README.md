# q7hook: our code at boot, no flash write

Runs our code at every boot without writing to flash, by using a debug
switch the stock init scripts already honour.

How it runs: `/userdata/sys_debug_mode` makes `S88scinit` bind-mount
`/userdata/debug_dir/oem` over `/oem`. `S90robotManage.sh` then starts our
`Monitor` (this folder), which unmounts that again, starts `start.sh` in the
background and execs the stock `/oem/bin/Monitor`.

| Robot path | Source |
| --- | --- |
| `/userdata/debug_dir/oem/bin/Monitor` | `Monitor` |
| `/userdata/q7hook/start.sh` | `start.sh` |
| `/userdata/debug_dir/oem/bin/watchdog` | copy of stock `/oem/bin/watchdog` |
| `/userdata/debug_dir/oem/sysconf/` | copy of stock `/oem/sysconf/`, with `logServer.ini` `mode = 0` (no log upload) |

`start.sh` mounts `/userdata/root_home` over `/root` (SSH key login after a
reboot), then runs every executable `/userdata/q7hook/start.d/*.sh`. Log:
`/userdata/q7hook/boot.log`.

- Skip our payload but keep the hook: `touch /userdata/q7hook/disable`.
- Remove: `rm /userdata/sys_debug_mode && sync && reboot`, and only then
  `rm -rf /userdata/debug_dir /userdata/q7hook`. Removing the folder while the
  flag exists makes the next boot copy all 45.8 MB of `/oem` into `/userdata`.
- After editing `Monitor` or `start.sh` here, copy it with
  `ssh q7b 'cat > <robot path>' < <file>` and check it with `sh -n`.

# roborock-q7b

Root access and local control for the Roborock Q7B robot vacuum, without
opening it and without a firmware update, plus the tools used to get there.

Tested on one Q7B (`roborock.vacuum.sc01`, hardware SKU `S031APRO`) on
firmware 03.01.70 (build 2025_07_15; kernel 4.9.84 armv7l, BusyBox 1.20.2).
Other firmware may behave differently. Everything here is at your own risk.

**Do not update the firmware.** Newer versions may close these routes. Turn
automatic updates off (`q7_cloud.py silent-off`) and never accept an update
in the app.

## How root works

1. **Owner command channel.** Pair the robot with the official app and get
   the owner's cloud session (`q7_cloud.py login`). `q7_mqtt.py` then sends
   the same MQTT commands the app sends.
2. **Read any file.** `service.upload_record_by_url {"url": PATH}` is meant
   for cleaning-record maps, but it returns any file on the robot as plain
   bytes over the map channel (protocol 301, or 300 parts closed by a 301 for
   big files). The handler, `rriot_client`, runs as root. `q7_mqtt.py pull`
   saves the result.
3. **Write a file.** `service.download_voice_type` installs a voice pack (a
   plain ZIP, no signature) from an owner-supplied URL and md5. The robot
   unzips it as root without stripping `../`, so an entry can land anywhere
   on the writable `/userdata`. Build the pack with `make_voice_probe.py`
   and serve it with `q7_serve.py`.
4. **Switch SSH on.** `/etc/init.d/S50sshd` starts sshd only if
   `/userdata/debug_mode` exists (`S99adbd` starts USB adbd on the same
   switch). A voice pack that creates that file, then one reboot, opens
   port 22. `/userdata` is read-write ubifs, so the switch survives reboots;
   a factory reset probably removes it.
5. **Root password.** Root's password comes from vendor storage slot 33
   (`SEC_KEY2`): at boot `/oem/bin/generate_rr_passwd` writes root's entry
   into `/userdata/shadow/shadow`, bind-mounted over `/etc/shadow`. Factory
   getter 0xF7 (see below) returns the same 16-character value;
   `q7_pwcheck.py` checks a candidate against the pulled shadow file.

Off again: `rm /userdata/debug_mode /userdata/adb_mode`, then reboot.

Notes:

- The root filesystem is read-only squashfs, and `/root` with it. For key
  login, put `authorized_keys` in `/userdata/root_home/.ssh/` and bind-mount
  that folder over `/root`. The boot hook below does this at every boot;
  `q7_connect.sh` restores the mount with the password if the key is refused.
- Settings in `/userdata/config/` are overwritten from `/oem/sysconf/` at
  every boot, so changes there do not stick. The boot hook can change them.
- The robot runs OpenSSH 5.6: only RSA keys, and legacy RSA/SHA1 algorithms
  (enabled for this host only in [ssh/q7b.ssh_config](ssh/q7b.ssh_config)).
- Serial (3.3 V) shows U-Boot only. The kernel console is off
  (`console=null`), so there is no serial login.
- Firmware updates are AES-128-ECB with one firmware-wide key, which is not
  public. `keyscan.py` tests candidates against its sha256 (in `q7_cloud.py`).

## Boot hook

[robot/q7hook](robot/q7hook/README.md) runs our code at every boot without
writing to flash. It restores the key login and turns the vendor log upload
off (`logServer.ini` `mode = 0`).

## Factory mode

1. Hold Power until the robot is off, wait 15 seconds.
2. Put it flat on the floor, off the dock.
3. Hold Home (dock), then also hold Power, keep both held until the chime ends.

The robot then runs its own access point (`RCE...`), password
`test3irobotix` (the factory default), robot at `192.168.5.1`, ports 53 and
6001. `q7_recon.py` reads the factory getters on 6001. A normal power cycle
leaves factory mode. Never send factory command 0x70 blindly: in the sibling
3irobotix firmware it wraps the device-info write.

## Setup

Secrets and robot data stay out of this repository, in
`~/.config/roborock-q7b/` (0700, files 0600): the cloud session
(`account.json`, `device.json`), `root_password`, the SSH key `id_rsa_root`,
the pinned `known_hosts`, pulled files (`pulls/`) and backups (`backup/`).

```sh
python3 -m venv ~/.config/roborock-q7b/venv
~/.config/roborock-q7b/venv/bin/pip install -r requirements.txt
ln -s "$PWD/tools" ~/.config/roborock-q7b/tools
printf 'Q7_HOST=<robot address>\n' > ~/.config/roborock-q7b/q7.env
```

Add `Q7_JUMP=<ssh host>` to `q7.env` when this machine cannot reach the
robot's network directly (for example a separate IoT network behind the
router). Append [ssh/q7b.ssh_config](ssh/q7b.ssh_config) to `~/.ssh/config`
with the robot's address, then `ssh q7b`.

Run the Python tools with that venv:
`~/.config/roborock-q7b/venv/bin/python -I tools/<tool>.py`.

## Tools

| Tool | Does |
| --- | --- |
| `q7_ssh.sh`, `q7_askpass.sh` | root SSH with the stored password (one command, no terminal) |
| `q7_connect.sh` | ProxyCommand for `ssh q7b`, restores the key mount after a reboot |
| `q7_mqtt.py` | owner MQTT channel: `props`, `call METHOD JSON` (allow-list, `ota.*` always refused), `pull` (read a robot file) |
| `q7_pullmany.sh` | read several robot files through `pull` |
| `q7_show.py` | print pulled files with secrets masked (best effort) |
| `q7_cloud.py` | cloud REST: `login`, `status`, `silent-off`, `fwinfo`; never starts an update |
| `q7_backup.py` | read-only flash backup (each partition md5-checked against the robot) plus a `/userdata` tar |
| `q7_recon.py`, `probe80.py` | factory-mode protocol on port 6001 |
| `q7_serve.py` | plain HTTP file server for voice packs |
| `make_voice_probe.py` | build a voice pack (ZIP) |
| `unpack_apkg.py` | unpack a firmware `aPKG` (SStarOta) package |
| `q7_pwcheck.py` | check a candidate root password against the pulled shadow file |
| `q7_wait22.py` | wait for the robot's SSH port after a restart |
| `q7_scheme_dock.py` | show or set the dock pose in a saved map file (`scheme_data.info<map_id>`) after the dock moves |
| `keyscan.py` | test candidates against the firmware update key's hash |
| `elfx.py`, `armdis.py`, `armcallers.py`, `strxref.py` | static analysis of the robot's ARM binaries (capstone) |

Masking in the tools is best effort: short values and `--raw` output pass
through. Read tool output before you share it.

## License

[MIT](LICENSE)

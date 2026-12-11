# roborock-q7b

Root access and local control for the Roborock Q7B robot vacuum, without
opening it and without a firmware update, plus the tools used to get there.

Tested on one Q7B (`roborock.vacuum.sc01`, hardware SKU `S031APRO`) on
firmware 03.01.70 (build 2025_07_15; kernel 4.9.84 armv7l, BusyBox 1.20.2).
Other firmware may behave differently. Everything here is at your own risk.

**Do not update the firmware.** Newer versions may close these routes. Turn
automatic updates off (`q7_cloud.py silent-off`) and never accept an update
in the app.

## How it works

Three holes, all reachable without opening the robot:

1. **The root password is handed out in factory mode.** A button combo puts
   the robot in factory mode, with its own Wi-Fi and a test service on port
   6001. Command 0xF7 there returns a stored 16-character value, which is
   root's password (from vendor storage slot 33; at boot
   `/oem/bin/generate_rr_passwd` writes it into `/etc/shadow`).
2. **Any file can be read.** The owner command `service.upload_record_by_url`
   is meant to send one cleaning map to the app, but it returns any file you
   name, read as root. That confirms the password against `/etc/shadow` and
   shows how SSH is switched on.
3. **A language pack can write a file.** The app installs voice (language)
   packs from a URL and md5 it supplies. A pack is a plain ZIP, and the robot
   unzips it as root without stopping `../`. One extra entry creates
   `/userdata/debug_mode`, and the startup script starts SSH (and USB adb)
   whenever that file exists. It survives reboots.

The owner commands go through Roborock's cloud with your own account, the
same way the app sends them.

## Step by step

You need: the robot on firmware 03.01.70, the Roborock app, Python 3, and a
computer the robot can reach over HTTP on your network. Steps 3, 5 and 6
change the robot (update settings, the switch file, your SSH key);
everything else only reads.

### 1. Set up

Secrets and robot data stay out of this repository, in
`~/.config/roborock-q7b/` (0700, files 0600).

```sh
git clone https://github.com/r4iju/roborock-q7b && cd roborock-q7b
mkdir -m 700 -p ~/.config/roborock-q7b/serve
python3 -m venv ~/.config/roborock-q7b/venv
~/.config/roborock-q7b/venv/bin/pip install -r requirements.txt
ln -s "$PWD/tools" ~/.config/roborock-q7b/tools
q7py() { ~/.config/roborock-q7b/venv/bin/python -I "$@"; }   # used below
```

### 2. Get the root password in factory mode

1. Hold Power until the robot is off, wait 15 seconds.
2. Put it flat on the floor, off the dock.
3. Hold Home (dock), then also hold Power, keep both held until the chime ends.
4. Join its Wi-Fi (`RCE...`, password `test3irobotix`, the factory default)
   and run:

```sh
q7py tools/q7_recon.py --ports 53,6001
```

This saves `recon-<time>.json` with the stored value (getter 0xF7); the
screen shows only its length. Turn the robot off and on to leave factory
mode, and rejoin your own Wi-Fi. Never send factory command 0x70: in the
sibling 3irobotix firmware it wraps the device-info write.

### 3. Pair, sign in, stop updates

Pair the robot in the Roborock app if it isn't yet, and never accept an
update. Then sign in with the same account (a code arrives by email) and
switch automatic updates off, in the cloud and on the robot:

```sh
q7py tools/q7_cloud.py login --email you@example.com
q7py tools/q7_cloud.py silent-off
q7py tools/q7_mqtt.py call prop.set '{"privacy": {"auto_upgrade": 0}}' --force
q7py tools/q7_cloud.py status          # firmware 03.01.70
q7py tools/q7_mqtt.py props            # note voice_type_version
```

### 4. Confirm the password, pin the host key

```sh
q7py tools/q7_mqtt.py pull service.upload_record_by_url '{"url": "/etc/shadow"}' --name etc_shadow
q7py tools/q7_pwcheck.py               # MATCH: saved to root_password
q7py tools/q7_mqtt.py pull service.upload_record_by_url '{"url": "/etc/ssh/ssh_host_rsa_key"}' --name hostkey
printf 'q7b %s\n' "$(ssh-keygen -y -f ~/.config/roborock-q7b/pulls/hostkey-*.raw)" > ~/.config/roborock-q7b/known_hosts
```

Pulled files land in `~/.config/roborock-q7b/pulls/`; the tool prints sizes
only. `q7_show.py` prints a pulled file with secrets masked.

### 5. Switch SSH on with a language pack

Download the official English pack (all packs are listed at
`https://us-app.roborock.com/app/talcc/voice-pkg/info?time=<unix time in ms>`),
add the switch file to it and serve it:

```sh
curl -fsSO https://us-app.roborock.com/app/talcc/voice-pkg/package/en.pkg
q7py tools/make_voice_probe.py en.pkg ~/.config/roborock-q7b/serve/en-ssh.pkg /userdata/debug_mode   # prints the md5
q7py tools/q7_serve.py --bind 0.0.0.0 --port 443 --dir ~/.config/roborock-q7b/serve                  # keep running
```

In a second terminal, tell the robot to install it. Use this computer's
address, the md5 from above, and a `version` one higher than
`voice_type_version` from `props`:

```sh
q7py tools/q7_mqtt.py call service.download_voice_type \
  '{"type": 3, "file_url": "http://<this computer>:443/en-ssh.pkg", "file_md5": "<md5>", "file_name": "English", "version": <n>}' --force
q7py tools/q7_mqtt.py call service.get_voice_download              # repeat until packageStatus 15, progress 100
q7py tools/q7_mqtt.py pull service.upload_record_by_url '{"url": "/userdata/debug_mode"}' --name debug_mode   # a frame: the file exists
```

The server log shows the robot's download. Any host and plain HTTP work; we
used port 443. Stop the server, then turn the robot off and on.

### 6. Log in

```sh
printf 'Q7_HOST=<robot address>\n' > ~/.config/roborock-q7b/q7.env
tools/q7_ssh.sh id                     # root, with the stored password
```

For a normal `ssh q7b`, add a key and the SSH entry:

```sh
ssh-keygen -t rsa -b 3072 -N '' -f ~/.config/roborock-q7b/id_rsa_root    # OpenSSH 5.6: RSA only
tools/q7_ssh.sh "mkdir -p /userdata/root_home/.ssh && echo '$(cat ~/.config/roborock-q7b/id_rsa_root.pub)' > /userdata/root_home/.ssh/authorized_keys"
sed 's/ROBOT_ADDRESS/<robot address>/' ssh/q7b.ssh_config >> ~/.ssh/config
ssh q7b
```

`/root` is read-only, so the key sits in `/userdata/root_home`, bind-mounted
over `/root`. A reboot drops that mount; `q7_connect.sh` (the entry's
ProxyCommand) restores it with the password when the key is refused, and the
boot hook restores it at every boot.

If this computer cannot reach the robot's network directly (for example an
IoT network behind the router), add `Q7_JUMP=<ssh host>` to `q7.env`; the
tools then go through that host.

### 7. Boot hook (optional)

[robot/q7hook](robot/q7hook/README.md) runs your own scripts at every boot
without writing to flash: it restores the key login and turns the vendor log
upload off. Its README has the install steps.

### Undo

- SSH off: `ssh q7b 'rm /userdata/debug_mode /userdata/adb_mode'`, then reboot.
- Voice: install the official pack again (official URL and md5 from the
  list, a higher `version`).
- A factory reset that wipes `/userdata` probably removes everything above.

## Notes

- Settings in `/userdata/config/` are overwritten from `/oem/sysconf/` at
  every boot, so changes there do not stick. The boot hook can change them.
- Serial (3.3 V) shows U-Boot only. The kernel console is off
  (`console=null`), so there is no serial login.
- Firmware updates are AES-128-ECB with one firmware-wide key, which is not
  public. `keyscan.py` tests candidates against its sha256 (in `q7_cloud.py`).
- We signed in with a session taken from the app rather than `q7_cloud.py
  login`; the email login is python-roborock's standard flow. If you also
  have a `device.json` with a `home_id`, the tools use that home id.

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

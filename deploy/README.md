# Deployment (EDGE-M1-07)

`grainvision-edge.service` runs the existing `grainvision-edge` entry point (`python -m edge`)
as the unprivileged `grainvision` user on `127.0.0.1:8000`. `grainvision-kiosk.service` is a
user unit that waits for `/local/health` and then opens system Chromium `--kiosk` on the
loopback URL (`kiosk.sh`). No Docker, no Electron. LAN access is off: the settings refuse a
non-loopback `GV_EDGE_HOST`, and `kiosk.sh` refuses a non-loopback URL.

| Path | Purpose | Override |
|---|---|---|
| `/opt/grainvision-edge` | checkout, `.venv`, `kiosk-ui/dist` | `systemctl edit grainvision-edge` (`ExecStart=`, `GV_EDGE_KIOSK_DIST_DIR`) |
| `/var/lib/grainvision-edge` | data dir (SQLite, blobs, device credential) | `GV_EDGE_DATA_DIR` |
| `/etc/grainvision-edge/edge.env` | settings (`GV_EDGE_*`, see `edge.env.example`) | — |

## Install (Ubuntu / Raspberry Pi OS)

```bash
sudo useradd --system --home /var/lib/grainvision-edge --shell /usr/sbin/nologin grainvision
sudo mkdir -p /opt/grainvision-edge /etc/grainvision-edge
sudo chown "$USER" /opt/grainvision-edge
git clone https://github.com/PhilRice-Group-N/edge-client /opt/grainvision-edge
cd /opt/grainvision-edge   # then build the venv and kiosk-ui/dist as in the root README
sudo install -m 0640 -g grainvision deploy/edge.env.example /etc/grainvision-edge/edge.env
sudo install -m 0644 deploy/grainvision-edge.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now grainvision-edge
curl -fsS http://127.0.0.1:8000/local/health
```

Kiosk (display devices only, as the logged-in kiosk user; needs `sudo apt install chromium`
or `chromium-browser`):

```bash
mkdir -p ~/.config/systemd/user
cp /opt/grainvision-edge/deploy/grainvision-kiosk.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now grainvision-kiosk
```

Headless: skip the kiosk unit; the service does not need Chromium. Open the kiosk from a laptop
with `ssh -L 8100:127.0.0.1:8000 rpi` and http://127.0.0.1:8100.

Legacy Pi (EDGE-M3-02): add `grainvision` to the `video` and `gpio` groups and build the venv
with `--system-site-packages`. The service runs simulated until the relay is qualified (#34).
To reach a laptop api-server, open a reverse tunnel with
`ssh -R 127.0.0.1:18000:127.0.0.1:8000 rpi` and set `GV_EDGE_SYNC_URL=http://127.0.0.1:18000`.

Device enrollment (`python -m edge.identity enroll`) must run as `grainvision` with
`GV_EDGE_DATA_DIR=/var/lib/grainvision-edge` so the credential lands in the service's data dir.

## Operate

```bash
sudo systemctl start grainvision-edge
sudo systemctl stop grainvision-edge
sudo systemctl restart grainvision-edge
sudo systemctl status grainvision-edge
journalctl -u grainvision-edge -f            # service logs
journalctl --user -u grainvision-kiosk -f    # kiosk logs
```

`Restart=on-failure` restarts a crashed or killed service after 3 s (at most 5 starts in
5 min). Exit 2 (invalid settings) is not restarted: fix `edge.env` and start again. Stop
sends SIGTERM; uvicorn drains in-flight requests (20 s limit).

## Uninstall

```bash
systemctl --user disable --now grainvision-kiosk; rm ~/.config/systemd/user/grainvision-kiosk.service
sudo systemctl disable --now grainvision-edge
sudo rm /etc/systemd/system/grainvision-edge.service && sudo systemctl daemon-reload
sudo rm -r /opt/grainvision-edge /etc/grainvision-edge
# Data (captures, device credential) is kept: remove deliberately.
# sudo rm -r /var/lib/grainvision-edge && sudo userdel grainvision
```

## Development (manual start)

From the repository root, as in the root README: `GV_EDGE_PORT=8010 python -m edge`, then
`GV_KIOSK_URL=http://127.0.0.1:8010/ deploy/kiosk.sh` (or open the URL in any browser).

## Raspberry Pi over SSH

Physical Pi deployment is EDGE-M3-02 (#15). The steps are the install above, run over
`ssh pi@<pi-host>`. The service stays on loopback; reach the kiosk from a laptop through an
SSH forward instead of a LAN listener:

```bash
ssh -N -L 8000:127.0.0.1:8000 pi@<pi-host>    # then open http://127.0.0.1:8000/ locally
```

## Connecting to the laptop-hosted api-server

`GV_EDGE_SYNC_URL` must be `https://` unless it is loopback. Without TLS on the laptop, use a
reverse SSH tunnel from the Pi so sync traffic is encrypted by SSH and the api-server stays on
the laptop's loopback:

```bash
# on the Pi (or as a service), api-server listening on the laptop's 127.0.0.1:8001
ssh -N -L 8001:127.0.0.1:8001 <user>@<laptop-host>
# edge.env: GV_EDGE_SYNC_URL=http://127.0.0.1:8001
```

## LAN access (off)

Not implemented. Enabling it needs owner authorization, plus TLS and operator authentication
in a separately configured listener or gateway; never expose port 8000 directly.

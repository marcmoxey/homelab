# Ansible

Host configuration as code. Docker Compose (in `nas/` and `monitoring/`) runs the apps; Ansible sets up the machines they run on.
A second run should always report **`changed=0`**: that proves the code matches the servers.

## Layout

~~~
ansible/
├── ansible.cfg
├── inventory.yml        # hosts: nas, beelink, pi
├── group_vars/          # UFW rules and per-group settings
├── site.yml             # which roles run on which hosts
└── roles/
    ├── ssh_hardening/   # all hosts, the Pi included
    ├── base/            # servers (not the Pi)
    ├── docker/          # servers
    ├── tailscale/       # servers
    └── nas/             # NAS only
~~~

## Roles

| Role | Hosts | Manages |
|---|---|---|
| `ssh_hardening` | all, incl. pi | `sshd_config.d/10-hardening.conf`: keys only, no passwords, no root, 3 tries, no X11. Checked by `sshd -t`; stops if the user has no `authorized_keys` |
| `base` | nas, beelink | Base packages, UFW (default deny + allow list; `ufw_rules_removed` deletes retired holes), unattended-upgrades, timezone, binding to the Tailscale IP before it's up |
| `docker` | nas, beelink | Docker Engine + Compose plugin, `mmoxey` in the docker group, starts on boot |
| `tailscale` | nas, beelink | Tailscale package, starts on boot (login is manual: `sudo tailscale up`) |
| `nas` | nas | ZFS tools + 16 GiB ARC cap, imports `tank` (never creates), `/opt/appdata` mount, Samba (`smb.conf` from `nas/samba/`, checked by `testparm`), NUT config (non-secret files from `nas/nut/`), the 5 backup cron jobs |

## Not managed (secrets, from the password manager)

`.env` files, restic password/keys, NUT `upsd.users` + `upsmon.conf`, Samba user passwords, Tailscale login. See [`docs/rebuild.md`](../docs/rebuild.md).

## Running it

On the NAS itself (no SSH to itself needed):

~~~bash
cd /opt/stacks/ansible
ansible-playbook -i inventory.yml site.yml --limit nas -e ansible_connection=local --check --diff -K   # 1. dry run: read the diff
ansible-playbook -i inventory.yml site.yml --limit nas -e ansible_connection=local --diff -K           # 2. apply
ansible-playbook -i inventory.yml site.yml --limit nas -e ansible_connection=local -K | tail -3         # 3. expect changed=0
~~~

Beelink: run **on the Beelink itself** (the inventory uses `ansible_connection: local` for it). Same commands with `--limit beelink` and `-K`, without `-e ansible_connection=local`. Running it from the NAS would apply Beelink roles to the NAS.

Pi: run **from the Beelink** over SSH. Only `ssh_hardening` applies to it (UFW default-deny would block DNS, and Pi-hole runs bare metal).

~~~bash
cd /opt/stacks/ansible
ansible-playbook site.yml --limit pi --check --diff -K
ansible-playbook site.yml --limit pi --diff -K
~~~

**Wrong-machine guard:** the first play in `site.yml` checks each host's real hostname against its inventory name and stops before changing anything if they differ. Set `expected_hostname` in the inventory if a machine's hostname differs from its inventory name.

| Flag | Meaning |
|---|---|
| `--check` | Dry run: report what *would* change |
| `--diff` | Show the before/after of each change |
| `--limit nas` | Only this host |
| `-K` | Ask for the sudo password |

## Backup schedules

Cron jobs live in `roles/nas/tasks/main.yml`, **not** in `crontab -e`. Each has a `#Ansible: <name>` marker so reruns update instead of duplicating.

| Job | User | When |
|---|---|---|
| firefly-sync | root | 02:30 daily (SimpleFIN → Firefly; writes `firefly.prom` for FireflySyncStale) |
| bookstack-backup | mmoxey | 03:15 daily |
| firefly-backup | root | 03:20 daily |
| vaultwarden-backup | root | 03:45 daily |
| minecraft-backup-daily | mmoxey | 04:00 daily |
| restic-b2 | root | 05:00 daily |
| minecraft-backup-hourly | mmoxey | every hour, :00 |
| crowdsec-bouncer-prune | mmoxey | Sundays 06:00 (removes bouncers unseen for 7 days; never delete by name) |
| hba-temp | root | every minute (storcli -> `/var/lib/node_exporter/textfile/hba.prom`) |

To change one: edit the task, dry run, apply. To remove one: set `state: absent` on the task, run once, then delete the task.

## Gotchas learned the hard way

- **Check mode skips `command` tasks.** Read-only checks (like `zpool list`) need `check_mode: false`, or later tasks see no result.
- **Module defaults can silently change things.** `ansible.posix.mount` defaults to `passno: 0`, which would have turned off fsck for `/opt/appdata`. Set every field to match what's live.
- **GPG-key tasks show `changed` in check mode** (the download can't be compared). Harmless.
- **Read the `--diff` before applying.** A "changed" with no visible diff usually means owner/mode or comments only; confirm with `diff` on the real files.
- **UFW doesn't protect Docker ports.** Docker's iptables rules run before UFW's, so a published port is reachable whatever UFW says. The real control is binding each port to a specific IP (LAN or Tailscale) in compose.
- **`sensors-detect` finds no fan chip under Secure Boot** (`/dev/port: Operation not permitted`). Kernel drivers still load: the NAS uses `nct6683 force=1` (see the fan sensor tasks).

## Roles added Dec 2026 (postmortem #7)

| Role | Runs on | What it does |
|---|---|---|
| `tailscale` (addition) | all hosts | `tailscale set --accept-dns=false` when needed: servers use the LAN Pi-holes, not Tailscale DNS |
| `pihole_secondary` | beelink | Turns off the systemd-resolved stub (frees port 53), points `/etc/resolv.conf` at the real file, checks `monitoring/pihole/.env` exists, brings up Pi-hole + nebula-sync |

`pihole_secondary` stops with a clear message if `.env` is missing. Secrets never live in Git or Ansible.

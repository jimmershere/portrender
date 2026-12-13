# Running portrender on quasimodo

quasimodo (user `jimbro`, `ssh quasimodo` / `quasimodo-lan` from pop-os — **by name, never
by lease**; the `192.168.0.28` here died 2026-09-26) is where the web UI should live so it
is reachable from the fleet LAN. pop-os
runs no sshd, so everything is pushed *to* quasimodo, never pulled from pop-os.

> **Every IP in this file is a DHCP lease, not a fixture.** Both hosts have already moved
> once (quasimodo .20 -> .28, pop-os .9 -> .247, observed 2026-09-26), and the symptom is
> a dead tunnel rather than a dead service. Prefer `ssh quasimodo` — the alias is pinned
> in `~/.ssh/config`, so a new lease is one edit there. To find the host again by MAC:
> `/app/poplab/shiftmule/fleet-find.sh`. Verified .28 on 2026-09-27.

> Unverified at authoring time (built in a sandbox without SSH to the fleet): quasimodo's
> Python version, whether `systemctl --user` + linger are available, and whether outbound
> HTTPS to api.openai.com works from that box. Each step below prints what it found.

## 1. First deploy (from pop-os)

One command does portrender + clemtock + the key + services:

```bash
/app/portrender/scripts/deploy-quasimodo.sh
```

Step by step, if you prefer:

```bash
cd /app/portrender
shiftmule plan --scope portrender
shiftmule deploy --latest --scope portrender        # rsync -az --delete, excludes data/ .env .git
```

or, without shiftmule:

```bash
rsync -az --delete --exclude .git --exclude data --exclude .env --exclude __pycache__ \
      /app/portrender/ quasimodo:/app/portrender/
```

Either way `data/` and `.env` on quasimodo are never touched.

## 2. First run (on quasimodo)

```bash
ssh quasimodo
cd /app/portrender
python3 --version                      # need ≥ 3.11 (tomllib). If older: python3.11/3.12 from the distro.
python3 -m portrender doctor           # shows env files, sibling ventures, key presence
```

Key: portrender reads `OPENAI_API_KEY` from env, then `/app/portrender/.env`, then
`/app/tee-empire/.env`. The key lives in `/app/portrender/.env` on pop-os (chmod 600); it is
**excluded from the shiftmule push**, so copy it to quasimodo once by hand:

```bash
scp /app/portrender/.env quasimodo:/app/portrender/.env && ssh quasimodo chmod 600 /app/portrender/.env
```

clemtock on the same host reads that same file (`config.load_env_files()`), so one key serves both.

```bash
python3 -m portrender doctor --probe   # auth-only call, no spend
python3 -m portrender render -p "smoke" --dry-run -n 1
```

## 3. Serve on the LAN

Quick:

```bash
scripts/serve.sh start --iface enp2s0 --port 3070     # nohup/setsid, pid in data/portrender.pid
scripts/serve.sh status
```

Persistent (survives logout once `sudo loginctl enable-linger jimbro` has been run):

```bash
loginctl show-user "$USER" -p Linger          # want Linger=yes; else: sudo loginctl enable-linger $USER
scripts/install-user-service.sh --iface enp2s0 --port 3070
systemctl --user status portrender
```

Open **http://quasimodo:3070** from pop-os. If nothing answers, check ufw / firewalld on
quasimodo for ports 3070 (portrender) and 3053 (clemtock).

## 4. Update loop

pop-os edits → `git commit` → `shiftmule deploy --scope portrender` → the post-deploy hook
(`.shiftmule/hooks/post-deploy.sh`) restarts the user service and curls `/healthz`. If the
nested-ssh restart misbehaves (it did for clemtock), `ssh quasimodo systemctl --user restart portrender`.

## 5. clemtock next door

clemtock runs on quasimodo too (`/app/clemtock`, studio on :3053). Its setup is
`bash /app/clemtock/scripts/quasimodo-setup.sh` (ffmpeg, chromium, node, npm install, probe);
it reads the OpenAI key from `/app/portrender/.env`. portrender's `export --to clemtock`
drops PNGs into `/app/clemtock/assets/<category>/` and POSTs `/api/rescan`.

## 6. Where the renders live

Each host keeps its own `data/renders/` (PR-2 in CLAUDE.md). To bring quasimodo's renders back
to pop-os use rsync **without** `--delete`, quasimodo → pop-os direction only:

```bash
rsync -az quasimodo:/app/portrender/data/renders/ /app/portrender/data/renders/
```

Exports (`--to tee-empire|clemtock|au2`) are local file copies, so run them on the host that
holds the target checkout. On quasimodo all three live under `/app` (`/app/tee-empire`,
`/app/clemtock`, `/app/AU2`), which is the point of running portrender there. From pop-os,
`--to clemtock` needs `CLEMTOCK_DIR` pointing at a local checkout and `CLEMTOCK_URL=http://quasimodo:3053`
for the rescan poke; the plain file copy does not cross hosts.

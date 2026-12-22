# Deploying FORGE on one VM (the chosen setup)

The author chose this setup on 2026-11-12 (why: `DEPLOY.md`, "Recommended"). Everything runs on one
x86-64 Linux machine: the backend and frontend containers from `docker-compose.yml`, and Caddy
in front for HTTPS (`docker-compose.prod.yml`, `deploy/Caddyfile`). No API key goes on the
server: visitors bring their own, or use the offline parser.

**Worked example (the demo site was set up this way on 2026-12-01):** a Google Cloud e2-standard-2
(trial credit) with the Ubuntu 24.04 LTS Minimal x86/64 image. Steps 3–7 worked as written; the first
build took about 10 minutes. What differed:

- Step 7 needs a Python that can check HTTPS certificates. The python.org Python on the Mac has none
  installed (`CERTIFICATE_VERIFY_FAILED`); this works:
  `SSL_CERT_FILE=$(backend/.venv/bin/python -c "import certifi; print(certifi.where())") backend/.venv/bin/python backend/scripts/host_timing.py …`
- With the app's default limits, three large gear pairs and the High generative run timed out on this host
  (`docs/evidence/host-timing-defaults.md`), so `docker-compose.prod.yml` sets the site's own limits and hints
  (timed again in `docs/evidence/host-timing.md`): CAD builds up to 90 s,
  generative design at Draft and Fast only, the measured times in the app, a guided demo (a few minutes; how long depends on the server).
  On another host, re-time it (step 7) and set those variables in `.env`.

Steps marked **(you)** need an account, a payment or a credential: only the author does those.

## 1. Rent the machine (you)

- **x86-64**, not ARM (gmsh and pyamg have no ARM Linux wheels: FEA and generative design would
  switch off). At least **2 vCPU and 4 GB RAM**, 40 GB disk. Ubuntu 24.04.
- Add your SSH public key when creating it.
- Firewall: allow inbound TCP 22, 80 and 443 (and UDP 443 for HTTP/3), nothing else.
- Note the public IPv4 address.

Google Cloud's free trial covers a server of this size ([its terms](https://docs.cloud.google.com/free/docs/free-cloud-features)).

1. An SSH key on the Mac. First choose the user name you want on the VM, for example your own:
   `export VM_USER="$(whoami)"` (the commands below use `$VM_USER`). Then
   `ssh-keygen -t ed25519 -C "$VM_USER"` (Enter for the default file, then a passphrase). The text after
   the key becomes the user name on the VM. If you use a key you already have, set `VM_USER` to the text after it.
   If you already have such a key (`~/.ssh/id_ed25519.pub`), reuse it and skip to 2.
2. [cloud.google.com/free](https://cloud.google.com/free) → start the free trial, then create a
   project `forge` and open Compute Engine → VM instances (enable the API when asked).
3. **Create instance:**
   - Name `forge`; region `us-central1` (any zone).
   - Machine configuration: E2 → **e2-standard-2** (2 vCPU, 8 GB). Provisioning model Standard,
     not Spot (Spot VMs can be stopped at any time).
   - OS and storage → Change: **Ubuntu**, **Ubuntu 24.04 LTS, x86/64** (not Arm64), Balanced
     persistent disk, 30 GB.
   - Networking: tick **Allow HTTP traffic** and **Allow HTTPS traffic** (ports 80 and 443; SSH
     on 22 is open by default).
   - Security → Manage access → SSH keys → Add item: paste the whole of
     `~/.ssh/id_ed25519.pub` (copy it with `pbcopy < ~/.ssh/id_ed25519.pub`; never the file
     without `.pub`).
4. VPC network → IP addresses: on the `forge` VM's external address, **Promote to static IP**,
   so the address (and the site's name below) survives a restart. It is paid from the credit.

On this VM you log in as `$VM_USER`, not `root`: use `ssh $VM_USER@<ip>` and `sudo` below.

## 2. A host name

Caddy needs a host name for the HTTPS certificate. Either:

- **Your own domain:** add an `A` record pointing at the IP, e.g. `forge.example.org`; or
- **No DNS at all:** `<ip with dashes>.sslip.io` resolves to that IP by itself, e.g.
  `203-0-113-7.sslip.io` for 203.0.113.7. Fine for a hackathon demo link.

Below, `<host>` is that name.

## 3. Install Docker and git

```bash
ssh $VM_USER@<ip>
```

(`root@<ip>` on providers that log you in as root; then leave out `sudo`.)

```bash
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git && sudo usermod -aG docker $USER && docker compose version
```

`docker compose version` must be 2.24 or newer (the overlay uses `!reset`). Log out and back in
once (`exit`, then `ssh` again) so `docker` works without `sudo`.

## 3b. Harden the host (do this before step 5)

The first website VM was taken over on 2026-12-02 through a remote-code-execution hole in the
Next.js version it ran (GHSA-9qr9-h5gf-34mp, fixed in 15.5.29) and used to mine crypto-currency.
Keep the host small and patched:

- **Firewall: inbound TCP 22, 80, 443 and UDP 443 only.** On Google Cloud that is the default
  network's SSH rule plus the HTTP/HTTPS tick boxes of step 1; delete any other allow rule
  (VPC network → Firewall). Only Caddy publishes ports (`docker-compose.prod.yml`); never add a
  `ports:` entry for the backend or the frontend. (Docker bypasses `ufw` for published ports,
  so the provider's firewall is the one that counts.)
- **No cloud credentials on the VM.** Code running on a Google Cloud VM can ask the metadata
  server for its service account's token. FORGE needs none: when creating the instance, Security
  → Identity and API access → Service account: **No service account** (or, on an existing VM,
  stop it and change that under Edit). Don't put a GitHub deploy key on it either while the
  repository is public (step 4's `git clone https://…` needs none).
- **SSH with keys only.** Google's Ubuntu images already refuse passwords; check with
  `sudo sshd -T | grep -E "passwordauthentication|permitrootlogin"` (`no`, and `no` or
  `prohibit-password`).
- **Automatic security updates for the OS:**

```bash
sudo apt-get install -y unattended-upgrades && sudo dpkg-reconfigure -f noninteractive unattended-upgrades && systemctl is-enabled unattended-upgrades
```

- **Redeploy when an advisory lands.** OS updates don't touch what is inside the containers. The
  repository's CI fails on a high or critical advisory in the frontend's runtime packages and on
  any known advisory in the backend's Python packages, a daily workflow (`.github/workflows/audit.yml`)
  checks again when nobody pushes, and Dependabot opens the update pull requests. When one of
  them flags something: merge the fix, then rebuild with fresh base images (`--pull`, see
  "Updating" below). If the site can't be patched the same day, stop it (`docker compose ... down`).
- Both containers run as unprivileged users (`forge`, uid 10001, and `node`), and Caddy limits
  request bodies to 24 MB and adds the usual security headers (`deploy/Caddyfile`). A `forge-data`
  volume created by an older image (root-owned) needs, once:
  `docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --user root backend chown -R 10001:10001 /data`.
- **Signs of a compromise:** a CPU pinned at 100% with nobody using the site, unknown processes
  in `docker top <container>` or `top`, or outbound traffic the site doesn't make. Then stop the VM,
  don't reuse it or its disk, and deploy fresh from the repository.

## 4. Get the code

**Without a GitHub key on the VM, the simplest way: send it from the Mac** (no GitHub key on
the server, nothing for you to add on GitHub). The images are built from `backend/`,
`frontend/`, `deploy/` and the two Compose files only (nothing reads `docs/` or `.git` at run
time), about 0.7 MB packed. From the Mac:

```bash
# run from the repository root (the checkout you want to send)
git archive main backend frontend deploy docker-compose.yml docker-compose.prod.yml | ssh $VM_USER@<ip> "mkdir -p forge && cd forge && rm -rf backend frontend deploy && tar -x && echo $(git rev-parse --short main) > DEPLOYED_COMMIT"
```

It sends exactly what is committed on `main` (not uncommitted edits) and writes the commit it
sent to `~/forge/DEPLOYED_COMMIT`. The same command updates the server after a merge (it keeps
`~/forge/.env`); then run step 5's `docker compose … up -d --build` again.

Or, with git on the server (the repository is public, so no key is needed):

```bash
git clone https://github.com/fink827/forge-slayhacks.git forge && cd forge
```

## 5. Start it

```bash
cd ~/forge && echo "FORGE_DOMAIN=<host>" > .env
```

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

The first build takes a while (CadQuery, gmsh and the Next.js build; CI takes 10–20 minutes on
2 vCPU). The backend image runs its own smoke test while building, so a missing library fails
the build instead of the first request. `.env` here only holds the host name; it is git-ignored.
**Never put `ANTHROPIC_API_KEY` in it** (or in `backend/.env`).

## 6. Check it

From your Mac:

```bash
curl https://<host>/api/health
```

It must show `"status":"ok"`, `"cad":"ok"`, `"db":"ok"`, `"fea":true`, `"generative":true` and
`"configured":false` (no server key). Then open `https://<host>` and run the guided demo once.

**`"db":"error: attempt to write a readonly database"`** means the server can show pages but save
nothing: every new design fails. This happened on the live site: the data volume was created
while the backend image still ran as root, the image changed to an unprivileged user (uid 10001)
on 2026-12-03, and from the next redeploy every save failed with HTTP 500 while health said ok.
It was found and fixed on 2026-12-05. The fix (it keeps the data; a copy is made first):

```bash
docker exec -u 0 forge-backend-1 sh -c "cp -p /data/forge.db /data/forge.db.bak && chown -R forge:forge /data"
```

A volume first created by the current image is owned by that user already and needs nothing.

## 7. Re-time the limits on this machine

The 45 s CAD timeout, the 52-turn thread cap and the generative time hints were measured on the
development Mac. From your Mac, with nobody else using the site:

```bash
# run from the repository root (the checkout you want to send)
python3 backend/scripts/host_timing.py https://<host> --label "<provider, plan, vCPU, RAM; build date>" --out docs/evidence/host-timing.md
```

It takes about 10 minutes (add `--skip-high` to leave out the 3–5 minute generative run). Compare
the last build row of the report (the gear pair) with the CAD timeout `FORGE_CAD_TIMEOUT`, and decide
from the report whether the timeout, the thread cap or the UI hints should change.

## Updating after a merge

```bash
cd ~/forge && git pull && docker compose -f docker-compose.yml -f docker-compose.prod.yml build --pull && docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

(`build --pull` also fetches the newest Python, Node and Caddy base images, with their security fixes.)

(If the code was sent from the Mac, step 4's `git archive` command replaces `git pull`.)

**Then recreate Caddy if `deploy/Caddyfile` changed** (always safe; a few seconds offline):

```bash
cd ~/forge && docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --force-recreate caddy
```

`up -d` leaves the Caddy container running because its image did not change, and step 4's
`git archive` replaces the Caddyfile with a new file, while a running container keeps the old one
mounted. On 2026-12-04 the site ran the new code with the old Caddyfile (no security headers, no
body limit) until Caddy was recreated. Check with `curl -sI https://<host>/`: it must show
`strict-transport-security` and `x-content-type-options`.

**After every update, repeat step 6**, and build one part in the browser (type a request in the
start box): on 2026-12-05 a health check that only read did not show the save failure. Health now runs a
cached write probe and reports degraded if it fails, but the real browser save stays a separate end-to-end check.

Projects, share links and stored FEA runs live in the `forge-data` volume and survive this.
Generative design results are kept there too (`generative/` beside the database), so their download
links survive a restart (since 2026-11-28). The cache keeps the newest 64 and at most
`FORGE_GENERATIVE_MAX_MB` (default 1,000 MB, STEP files included), and a SQLite-only backup does not
contain them: copy `/data/generative` too if a restore must keep those downloads.

## Logs, stopping, cost

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml logs --tail 100
```

`docker compose ... down` stops it (add `-v` only to delete all projects). The VM costs money
until you delete it at the provider, after the last judging that uses the site (at least Jan 19,
2027).

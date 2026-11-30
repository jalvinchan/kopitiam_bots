# Run Kopitiam on an Oracle Cloud server

The relay moves from the laptop to an Oracle Cloud "Always Free" ARM VM in Singapore, so the bots answer 24/7. It still uses long polling: the server only makes outbound connections, so no inbound port is needed except SSH.

`YOUR_IP` below is the VM's public IP. The admin user on Ubuntu images is `ubuntu`.

## 1. Sign up

1. Sign up at [cloud.oracle.com](https://cloud.oracle.com) for the Free Tier. Oracle checks a card (a small hold, released later). Always Free resources cost nothing.
2. Home region: **Singapore** (`ap-singapore-1`). You cannot change the home region later, and Always Free VMs run only in the home region.

## 2. Create the VM

1. On the Mac, make an SSH key for the server (skip if you have one you want to use):
   ```
   ssh-keygen -t ed25519 -f ~/.ssh/kopitiam_oci
   ```
2. Compute -> Instances -> Create instance:
   - Image: **Canonical Ubuntu 24.04** (an LTS with Python 3.12; 22.04 has Python 3.10, which is too old).
   - Shape: **VM.Standard.A1.Flex** (Ampere ARM), 1 OCPU and 6 GB memory is plenty.
   - Networking: a public subnet, assign a public IPv4 address.
   - SSH keys: paste the contents of `~/.ssh/kopitiam_oci.pub`.
3. "Out of host capacity": try another availability domain, then a smaller shape, then try again later (often hours). Last fallback: **VM.Standard.E2.1.Micro** (AMD, 1 GB, also Always Free). The relay needs little memory, so it runs there too.
4. Firewall: Networking -> your VCN -> Security Lists -> default list. Inbound: keep only TCP 22. Delete every other ingress rule. Outbound: keep the default "all" rule.
5. Log in: `ssh -i ~/.ssh/kopitiam_oci ubuntu@YOUR_IP`. To skip the `-i`, add to `~/.ssh/config` on the Mac:
   ```
   Host kopitiam
     HostName YOUR_IP
     User ubuntu
     IdentityFile ~/.ssh/kopitiam_oci
   ```
   The rest of this guide uses `ssh kopitiam`.
6. On the server, make sure SSH takes keys only. sshd keeps the first value it reads, and it reads the files in `sshd_config.d/` in name order, so the file name starts with `00-`:
   ```
   echo 'PasswordAuthentication no
   KbdInteractiveAuthentication no' | sudo tee /etc/ssh/sshd_config.d/00-keys-only.conf
   sudo systemctl reload ssh
   sudo sshd -T | grep -E '^(passwordauthentication|kbdinteractiveauthentication)'   # both must say "no"
   ```
   Keep your current session open and test a new `ssh kopitiam` before you log out.
7. Optional: `sudo timedatectl set-timezone Asia/Singapore`, so log times read in Singapore time. The characters already get Singapore time from `timezone` in `config.toml`.

## 3. Put the code on the server and install

There is no git remote. The laptop pushes straight into the checkout on the server.

1. On the server, make an empty repo that takes pushes into its working tree:
   ```
   sudo apt-get install -y git          # usually there already
   sudo install -d -o ubuntu -g ubuntu /opt/kopitiam
   git init -b main /opt/kopitiam
   git -C /opt/kopitiam config receive.denyCurrentBranch updateInstead
   ```
2. On the Mac, in the kopitiam folder:
   ```
   git remote add server kopitiam:/opt/kopitiam
   git push server main
   ```
3. On the server:
   ```
   sudo /opt/kopitiam/deploy/install.sh
   ```
   It installs Python, git and tzdata, creates the system user `kopitiam`, the venv with the pinned packages from `requirements.txt`, `logs/` and `data/` (owned by `kopitiam`, mode 700), and the systemd unit. It does not enable or start the service. Run it again any time; it is safe to repeat.

The code belongs to `ubuntu`, `.venv` to `root`. The service user `kopitiam` can write only `logs/` and `data/`.

## 4. Copy secrets and settings (never through git)

`.env` holds the API keys and bot tokens. `config.local.toml` holds the chat and user IDs. `data/` and `logs/` hold friends' messages and the notes about them. None of these go in git. Copy them with `scp` and keep them readable only by `kopitiam`.

1. On the Mac, in the kopitiam folder:
   ```
   scp .env config.local.toml kopitiam:
   ```
2. On the server:
   ```
   sudo install -o kopitiam -g kopitiam -m 600 ~/.env ~/config.local.toml /opt/kopitiam/
   rm ~/.env ~/config.local.toml
   ```
3. Check `config.local.toml` for laptop paths: `ask_claude_path` and `ask_run_as` must match the server (step 8) or be removed. Edit it with `sudo nano /opt/kopitiam/config.local.toml` (owner and mode stay the same).

`data/state.json` is copied at the cutover (step 5), so it is the newest copy.

## 5. Cutover

Two relays on the same tokens fight over `getUpdates`: messages go to one or the other at random. Stop the laptop relay first.

1. On the Mac, stop the laptop relay and check it is gone:
   ```
   pkill -f 'python -m kopitiam'
   pgrep -fl 'python -m kopitiam' || echo stopped
   ```
   The laptop relay is started only by `./restart.sh` (detached, under `caffeinate`). Nothing starts it again by itself, but check: `launchctl list | grep -i kopitiam`, `ls ~/Library/LaunchAgents | grep -i kopitiam` and `crontab -l | grep -i kopitiam` must all show nothing. If a launchd plist exists (README, "Always on"), `launchctl unload` it and delete it. From now on no person and no bot (agent) may run `./restart.sh` or `python -m kopitiam` on the laptop. The simulator (`python -m kopitiam.sim`) is fine: it never polls Telegram.
2. On the Mac, copy the newest state:
   ```
   scp data/state.json kopitiam:
   ```
3. On the server:
   ```
   sudo install -o kopitiam -g kopitiam -m 600 ~/state.json /opt/kopitiam/data/state.json
   rm ~/state.json
   sudo systemctl enable --now kopitiam
   ```
   `enable` makes it start at every boot; `Restart=always` starts it again 10 seconds after a crash.

Rollback to the laptop: `sudo systemctl disable --now kopitiam` on the server, copy `data/state.json` back with `scp`, then `./restart.sh` on the Mac.

## 6. Check

```
systemctl status kopitiam
sudo tail -f /opt/kopitiam/logs/kopitiam.log      # the app's own log (rotated by the app)
journalctl -u kopitiam -n 50                       # start-up errors and crash tracebacks
```

The log lists the loaded config files and the bots. Then say `@your_kaypoh_bot hello` in the group and wait for the answer.

## 7. Update later

1. On the Mac: commit, then `git push server main`. The push updates the files in `/opt/kopitiam` (it is refused if someone changed files there by hand).
2. On the server: `sudo systemctl restart kopitiam`. If the change adds or changes Python packages (`requirements.txt`), run `sudo /opt/kopitiam/deploy/install.sh` first. If it changes `deploy/kopitiam.service`, run `install.sh` too (it copies the unit and reloads systemd).
3. Check as in step 6.

Rollback: on the server, `git -C /opt/kopitiam log --oneline -5`, then `git -C /opt/kopitiam reset --hard <good commit>` and `sudo systemctl restart kopitiam`. Fix the problem on the Mac and push again; if the push is refused because the server is now behind, use `git push --force server main`.

## 8. /ask on the server

`/ask` runs the `claude` CLI. As on the Mac (README, "run the CLI as a separate macOS user"), run it as a separate user that cannot read the relay's `.env`, `config.local.toml`, `data/` or `logs/`.

1. Create the user and install the CLI for it:
   ```
   sudo useradd --create-home --shell /bin/bash kopitiam-ask
   sudo -u kopitiam-ask -H bash -c 'curl -fsSL https://claude.ai/install.sh | bash'
   ```
   The CLI lands at `/home/kopitiam-ask/.local/bin/claude`.
2. Sign it in (you do this; it shows a link to open on the Mac and asks for the code):
   ```
   sudo -u kopitiam-ask -H /home/kopitiam-ask/.local/bin/claude
   ```
   Type `/login`, finish it, then quit. On Linux the login is a file in that user's `~/.claude`, so there is no keychain step.
3. Allow the service user to run only that command as `kopitiam-ask`, without a password:
   ```
   echo 'kopitiam ALL=(kopitiam-ask) NOPASSWD: /home/kopitiam-ask/.local/bin/claude *' | sudo tee /etc/sudoers.d/kopitiam-ask
   sudo chmod 440 /etc/sudoers.d/kopitiam-ask
   sudo visudo -c
   ```
4. In `/opt/kopitiam/config.local.toml`, under `[settings]`:
   ```toml
   ask_run_as = "kopitiam-ask"
   ask_claude_path = "/home/kopitiam-ask/.local/bin/claude"
   ```
5. Test, then restart:
   ```
   sudo -u kopitiam sudo -n -u kopitiam-ask -H /home/kopitiam-ask/.local/bin/claude -p "say hi" --tools ""
   sudo ls /opt/kopitiam/data && sudo -u kopitiam-ask ls /opt/kopitiam/data    # the second must fail: Permission denied
   sudo -u kopitiam-ask cat /opt/kopitiam/.env                                   # must fail: Permission denied
   sudo -u kopitiam-ask cat /opt/kopitiam/config.local.toml                      # must fail: Permission denied
   sudo systemctl restart kopitiam
   ```

To start without `/ask`: skip this step and remove `ask_run_as` and `ask_claude_path` from `config.local.toml`. `/ask` then answers with its failure line (the CLI is not found) and logs a warning. To refuse it outright, set `ask_allowed_user_ids = []`.

## Notes: what differs from the Mac

- `restart.sh` uses `caffeinate` (macOS only) and the README's launchd plist is macOS only. On the server, systemd does both jobs; do not use `restart.sh` there.
- The app logs to `logs/kopitiam.log` and also to stderr, so `journalctl` has a copy of each line too. journald limits its own size.
- `/ask` runs in a new folder under `/tmp`; the service has a private `/tmp` that the `kopitiam-ask` child shares.
- The unit does not set `NoNewPrivileges` or `ProtectHome`: both would break the `sudo` path for `/ask`. The comments in `kopitiam.service` say why.

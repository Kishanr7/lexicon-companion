# Put it online for free (Oracle Cloud Always Free)

This gives you your own always-on server with HTTPS at **₹0 a month**. It takes about
20–30 minutes once. After that the server updates itself whenever a new release is
tagged and backs up your words every day.

The same steps work on any Ubuntu server (a paid VPS, a spare PC): skip to step 3 and
run `sudo bash deploy/cloud-init.sh`.

## 1. Create the Oracle Cloud account

1. Sign up at <https://www.oracle.com/cloud/free/>.
2. **Home region:** choose **India West (Mumbai)** or **India South (Hyderabad)**. It
   can't be changed later, and free servers only run in the home region.
3. A card is needed to verify you; Always Free resources are not charged. If sign-up
   is refused, waiting a day or using a different card sometimes helps.
4. **Recommended:** once in, upgrade the account to **Pay As You Go** (Billing → Upgrade).
   You still pay nothing while you stay within the Always Free limits, and Oracle does
   not reclaim idle servers on these accounts. On a free-trial account, a server that
   sits idle for a week can be reclaimed, and with it your words. Set a budget alert of
   ₹1 (Billing → Budgets) so you'd hear about any charge at once.

## 2. Edit the setup script

Open [`deploy/cloud-init.sh`](../deploy/cloud-init.sh) and copy it. In your copy:

- Replace `CHANGE-ME` with **your own password** for the app. Each device signs in once.
- **If the repo is private**, paste the read-only deploy key between the quotes on the
  `DEPLOY_KEY=` line. If the repo is public, leave it empty.

## 3. Create the server

Compute → Instances → **Create instance**:

| Setting | Choose |
|---|---|
| Image | **Canonical Ubuntu 24.04** |
| Shape | **VM.Standard.A1.Flex** with 1 OCPU and 6 GB (Always Free). If it says "out of capacity", use **VM.Standard.E2.1.Micro** (also Always Free; enough for this app) |
| Networking | Keep the defaults; make sure **Assign a public IPv4 address** is on |
| SSH keys | Let Oracle generate a key pair and **save the private key** (for emergencies) |
| Advanced options → Management → **Cloud-init script** | Paste your edited script |

Click **Create**.

## 4. Open the web ports in Oracle's firewall

Instance → the **Subnet** link → **Default Security List** → **Add Ingress Rules**:

| Source CIDR | IP protocol | Destination port |
|---|---|---|
| `0.0.0.0/0` | TCP | `80` |
| `0.0.0.0/0` | TCP | `443` |

(The script opens the same ports inside the server; this opens them in Oracle's
network.)

## 5. Open the app

Wait about 5 minutes after the server shows **Running**. Your address is the public IP
with dashes, ending in `.sslip.io`. For public IP `140.238.1.23` it is:

**`https://140-238-1-23.sslip.io`**

Open it on your phone. The first time, choose **your admin username and password** and
enter your `LEXICON_PASSWORD` as the **setup code**. Then **Add to Home Screen**
(iPhone: Share → Add to Home Screen; Android: ⋮ → Install app).

`sslip.io` is a free service that turns an IP address into a name, so the server can
get a real HTTPS certificate without you buying a domain. For a real name (a domain
you bought, or a free one such as `lexicon.yourname.is-a.dev`), point it at the server's
IP, add `LEXICON_HOSTNAME=lexicon.yourname.is-a.dev` to `/opt/lexicon/app/deploy/.env`
and run `sudo bash /opt/lexicon/app/deploy/update.sh`. Both addresses then work.

## Living with it

- **Updates:** every 15 minutes the server checks for a new release tag and deploys it.
  Nothing to do.
- **Backups:** a copy of the database is made every day and kept for 14 days, on the
  server. For a copy off the server, use **More → Download JSON** now and then.
- **Invite friends:** More → People → Invite a reader, and send them the link.
- **Change your password:** More → Your account. Forgot the admin password? Over SSH run
  `sudo docker compose -f /opt/lexicon/app/deploy/compose.prod.yaml --env-file /opt/lexicon/app/deploy/.env exec lexicon lexicon-companion reset-link YOUR-USERNAME`
  and open the link it prints (replace the address with yours).
- **Something wrong?** Instance → **Console connection** or SSH with the saved key, then
  `sudo journalctl -u lexicon-update -n 50` and
  `sudo docker compose -f /opt/lexicon/app/deploy/compose.prod.yaml --env-file /opt/lexicon/app/deploy/.env logs`.

## Releasing

Before the first PyPI release, the owner completes these steps.

1. Check that the package name `lexicon-companion` is available on PyPI.
2. In PyPI account settings under Publishing, add a pending GitHub Trusted Publisher for project `lexicon-companion`, owner `Kishanr7`, repository `lexicon-companion`, workflow `publish.yml`, and environment `pypi`. [PyPI setup guide](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
3. In GitHub Settings → Environments, create `pypi` and configure `Kishanr7` as a required reviewer. Allow the owner to approve a run they initiated.

For each release, wait for the tests workflow on the main commit to pass, review the draft and publish it. The publish workflow checks the tag, commit, CI and package version, builds and installs the wheel, and verifies its bundled assets. Review the build and approve the pending environment deployment to upload both distributions to PyPI.

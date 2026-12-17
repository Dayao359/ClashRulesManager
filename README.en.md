<p align="center">
  <img src=".github/readme/logo.svg" width="76" height="76" alt="Clash Rules Manager">
</p>

<h1 align="center">Clash Rules Manager</h1>

<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong></p>

<p align="center">
  <strong>Edit a rule once. Keep your devices in sync.</strong><br>
  Manage Mihomo rules in one place. Each device keeps its own nodes, DNS and TUN settings.
</p>

<p align="center">
  <a href="#run-locally"><img src=".github/readme/python.svg" alt="Python 3.13"></a>
  <a href="backend/requirements.txt"><img src=".github/readme/django.svg" alt="Django 5.2"></a>
  <a href="deploy/README.md"><img src=".github/readme/compose.svg" alt="Docker Compose"></a>
  <a href="LICENSE"><img src=".github/readme/license.svg" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#run-locally">Run locally</a> · <a href="deploy/README.md">Self-host</a> · <a href="#connect-a-device">Connect a device</a> · <a href="V2.md">V2 group management</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/readme/desktop-dark.png">
    <img src=".github/readme/desktop.png" width="100%" alt="Rule list with domain and subnet matches, assigned groups, status, and rule order">
  </picture>
</p>

## One rule on three devices

Suppose you want your work computer, phone and home server to use the GitHub group for developer documentation. From your phone, add a domain suffix rule for `docs.example.org`, save it and preview `api.docs.example.org`. Each device assigned to the group picks up the change on its next refresh. Your laptop and phone can still use different nodes.

<p align="center">
  <img src=".github/readme/edit.png" width="31%" alt="Assign docs.example.org to the GitHub group">
  <img src=".github/readme/preview.png" width="31%" alt="Check that api.docs.example.org matches GitHub first">
  <img src=".github/readme/devices.png" width="31%" alt="Check a device’s last request time">
</p>
<p align="center"><sub>Mobile browser · Edit a rule / Preview a match / Check devices · Sample data</sub></p>

## Choose what to sync

| What you want to change | Start here | How it reaches a device |
| --- | --- | --- |
| Domains and subnets in existing groups | [V1 rule management](#connect-a-device) | Mihomo polls `rule-providers` every five minutes by default |
| Group names, order and assignments | [V2 group management](V2.md) | A local tool merges the manifest into a copy of your YAML and validates it. Your client loads the result. |

> Start with one test device. V1 and V2 have separate databases, administrators and device credentials. V2 is a preview. Whether a new profile loads automatically depends on the client.

## Run locally

Use Python 3.13 and start in the project root.

**Windows · PowerShell**

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\Start.cmd
```

**Linux / macOS**

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python backend/manage.py local
```

1. Open the [local dashboard](http://127.0.0.1:8765/) and create an administrator. A new installation has nine default groups, no rules and no devices.
2. In **分流规则** (Rules), add `docs.example.org` as a domain suffix, assign it to GitHub, enable the rule and save.
3. Open **匹配预览** (Match preview) and enter `api.docs.example.org`. Check that GitHub is the first match.

Local mode listens on loopback only. Press Ctrl+C to stop it. For the V2 preview, run `StartV2.cmd` on Windows or see the [V2 guide](V2.md). The dashboard and detailed guides are in Chinese.

## Self-host with Docker Compose

Use an HTTPS hostname reachable from every device. On a phone, `127.0.0.1` points to the phone itself. These steps assume a fresh Linux installation, Docker Compose and a reverse proxy that handles TLS.

```sh
test -f .env || cp .env.example .env
# Set CRM_PUBLIC_URL in .env to your HTTPS origin before continuing.
sudo install -d -m 700 -o 10001 -g 10001 ./data/docker-v1
docker compose --env-file .env up -d --build --wait
docker compose --env-file .env exec app python manage.py createsuperuser
```

The service binds to `127.0.0.1:8765` on the host. Follow the [deployment guide](deploy/README.md) to configure the reverse proxy and verify login and download permissions. V2 has its own Compose file.

## Connect a device

1. **Assign rules.** Under **接入设备** (Devices), create a separate credential for each device. Select the groups it should receive and map them to existing group names in that client. Store the generated script or YAML securely. The credential is shown only once.
2. **Back up the client's configuration.** In Clash Verge, use **接入 Windows** and merge the generated code into the global extension script under Subscriptions. Keep one `main` function. Other Mihomo clients that support custom request headers can merge the generated `rule-providers` and `rules` sections. Keep local exceptions and place `RULE-SET` entries before the fallback.
3. **Check the result.** Review the fallback route, validate the configuration and enable rule mode. Refresh the providers once. The dashboard shows the latest request time. Check a new connection in the client to confirm the outbound route.

For subsequent rule changes, edit the rule in your browser. Network conditions and device sleep can delay updates. Node subscriptions stay on each device. The server does not need node passwords, subscription URLs or full client profiles.

## Data and recovery

- Local V1 data lives in `data/`. The V2 preview uses `data/v2-preview/`. Keep separate backups of the database and the Django secret.
- With the virtual environment active, run `python backend/manage.py backup` for a V1 database snapshot. For containers, see [backup instructions](deploy/README.md#备份和更新).
- Restoring a shared rule version affects every device using it. To disconnect one device, restore its own configuration and revoke its access. Cached rules can remain active on that device.

## Developer resources

| Area | Code |
| --- | --- |
| Match preview, publishing and rollback | [Rules](backend/routing/) |
| Merging local rules in Clash Verge | [Extension script](backend/routing/verge.js) |
| Assigning groups to devices | [V2 layouts](backend/dispatch/layouts.py) |
| Generating and validating local YAML | [Merge logic](backend/dispatch/merge.py) · [Sync utility](backend/dispatch/sync.py) |
| Environment and containers | [Environment example](.env.example) · [Deployment](deploy/) |

## Contributing and testing

On Windows, run `.\Test.ps1` and `.\TestV2.ps1`. Install Node.js to test the Verge script. To include loopback integration tests, supply the path to a separate Mihomo executable.

```powershell
.\Test.ps1 -Mihomo 'C:\Tools\mihomo.exe'
.\TestV2.ps1 -Mihomo 'C:\Tools\mihomo.exe'
```

On Linux or macOS, activate the virtual environment and run `python backend/manage.py test routing.tests` and `DJANGO_SETTINGS_MODULE=config.v2 python backend/manage.py test dispatch.tests`. Tests that require unavailable external tools are skipped.

Use example domains when reporting problems. Follow the [security notes](SECURITY.md) to remove device credentials, subscription links and private configurations from logs and screenshots.

## License

[MIT](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

This package includes the dashboard, the Verge script generator and the V2 tools. Bring your own client and proxy core. Device-specific hot reload scripts and personal phone profile templates are excluded.

# 3. Installing Magic Automation Manager

## 3.1 Downloading the Installation Package

Back up Home Assistant before installing. Choose one installation method. If you already have a working Mini, keep its Home Assistant integration entry and its pairing.

**HACS custom repository** · If HACS is already installed, open HACS → ⋮ → Custom repositories. Add `https://github.com/mraquino007/magic-automation-manager-ha-release` as **Integration**. Find **Magic Automation Manager**, select **Download** and verify v0.0.6. Restart Home Assistant and continue to [Chapter 4](04-dashboard.md). If this version is missing, stop and check the repository URL. This pilot has been tested with the manual ZIP. HACS installation still needs verification on a live system.

**Manual installation** · Follow the steps below. For an existing manual install, back up the current integration folder outside `custom_components`, replace only that folder with the verified version, then check configuration and restart. Keep the existing integration entry. If the upgrade fails, restore your backup.

1. Create a backup under **Settings → System → Backups**. Keep a copy you can restore.
2. Open the [v0.0.6 release](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/tag/v0.0.6) for Mini build 803.
3. Download [MAM-0.0.6.zip](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/download/v0.0.6/MAM-0.0.6.zip) and [SHA256SUMS](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/download/v0.0.6/SHA256SUMS). Skip the automatic source archives. Check the ZIP against the supplied SHA-256 before extracting it. Stop if the hashes differ.

On a Mac, open Terminal, type `shasum -a 256 ` followed by a space, drag the ZIP into the window and press Return. On Windows, open PowerShell, type `Get-FileHash ` followed by a space, drag the ZIP into the window and press Enter. Compare the full hash, ignoring letter case.

## 3.2 Extracting the Installation Package

On a Mac, double-click the ZIP in Finder. On Windows, right-click the ZIP, choose **Extract All**, then **Extract**. If your maintainer supplied an extracted directory, open it directly.

Open the extracted folders until you find `custom_components`. Inside it, locate `magic_automation_manager`. Open that folder once to verify that it contains `manifest.json`, then go back one level.

> **Leave this window open.** You will copy the entire **magic_automation_manager** folder in step 3.4. Extracting the ZIP on your computer alone leaves HA unchanged.



## 3.3 Accessing the Home Assistant Configuration Folder

Open a second file window. Your destination is the folder that contains `configuration.yaml`. Leave that file unchanged. If you already have access, skip to 3.4.
1. On Home Assistant OS, go to **Settings → Apps → Install app**. Install **Samba share** if needed. In its **Configuration**, set separate share credentials, enable the **config** share and save. Under **Info**, choose **Start**.
2. Find HA's local address under **Settings → System → Network**. Replace the example address below with yours. Omit browser ports and dashboard paths.
3. On Mac, choose **Finder → Go → Connect to Server** and enter `smb://192.168.1.20/config`. On Windows, enter `\\192.168.1.20\config` in File Explorer's address bar. Sign in with the share credentials.
4. Check for `configuration.yaml`. For HA Container, use the host folder mapped to `/config`. Ask the maintainer to identify it if necessary.

## 3.4 Installing the Integration Files

In the HA window, find or create `custom_components` beside `configuration.yaml`. Open it. In the extracted window, copy **magic_automation_manager** and paste it into the open HA folder.

```text
config/
├── configuration.yaml
└── custom_components/
    └── magic_automation_manager/
        ├── manifest.json
        ├── brand/
        ├── frontend/
        ├── translations/
        └── … remaining package files
```

There must be exactly one **custom_components** level. Keep every other integration intact. If prompted to replace an existing folder, cancel. For an approved upgrade, preserve the previous package outside this directory and replace the component as a whole. Keep the HA integration entry.



## 3.5 Restarting Home Assistant
1. Run **Check configuration** under **Developer tools → YAML** if available. Resolve configuration errors before proceeding.
2. Open **Settings**. In the upper-right corner, open the three-dot menu and choose **Restart Home Assistant**.

![Open the Settings menu](images/menu.png)


3. Choose **Restart Home Assistant** again. A quick reload cannot load the newly installed files.

![Choose the full restart](images/restart.png)


4. Confirm **Restart**. Keep the browser open while HA reconnects.

![Confirm the restart](images/confirm.png)


5. Wait until the dashboard responds. You can close the file share. If you enabled Samba only for this installation, stop it when you finish.

> **Checkpoint** — HA opens normally. A new integration still needs to be added. If HA does not return, see [installation recovery](09-troubleshooting.md#91-installation-issues).

[Previous](02-preparation.md) · [Contents](README.md) · [Next](04-dashboard.md)

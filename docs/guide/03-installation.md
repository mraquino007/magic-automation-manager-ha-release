# 3. Installing Magic Automation Manager

## 3.1 Install from Marketplace

Start with an administrator account and a current backup under **Settings → System → Backups**. Use Home Assistant 2026.11 or later and Manager v1.0.0-rc.4. Some screenshots show earlier versions. Verify v1.0.0-rc.4 before installation. For Home Assistant 2026.11 or later, use the built-in [Marketplace](https://www.home-assistant.io/integrations/marketplace/). If your installation has no Marketplace, use the [manual method](#32-manual-installation) instead. Choose one method.

![Marketplace in Home Assistant Settings](images/qa-settings.jpg)

### Add the repository

![Browse toolbar with Add from link at the top right](images/qa-market.jpg)

1. Open **Settings → Marketplace** and choose **Add from link** in the upper-right corner.
2. On first use, read the community software warning. Continue only if you trust the source and accept the risks. If the catalog reopens, choose **Add from link** again.
3. Paste the following address into **GitHub link** and select **Add**.

```text
https://github.com/mraquino007/magic-automation-manager-ha-release
```

Use the repository address above, even if you downloaded a ZIP earlier. The installer website and individual release links will not work in this field.

![GitHub link filled with the public distribution repository](images/qa-github.jpg)

### Connect GitHub

If GitHub is already connected, skip to the installation steps.

1. Choose **Continue** when Home Assistant asks to connect GitHub. Keep this window open.
2. Open [github.com/login/device](https://github.com/login/device) in another tab. Sign in to GitHub there and enter the temporary code displayed by Home Assistant.
3. Check the application and permissions before authorizing. The Marketplace requests access to public information for custom repositories. Return to Home Assistant and wait for the dialog to close automatically. Keep the code private.

### Install and set up

Open **Settings → Devices & services → Marketplace** and select the repository device. Enable its **Pre-release** entity, then turn the switch on. Return to Marketplace and select **v1.0.0-rc.4**. If it is unavailable, use the manual ZIP method below. Do not install v0.0.7 for build 1501. See the [Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/).

1. In **Explore**, search for **Magic Automation Manager**. If prompted for the repository type, choose **Integration**.
2. Confirm that **View source** points to [mraquino007/magic-automation-manager-ha-release](https://github.com/mraquino007/magic-automation-manager-ha-release). For Mini build 1501, choose **v1.0.0-rc.4**. Use **Install another version** if needed.
3. Choose **Install**, review the publisher and version, then confirm **Install**.
4. When **Set up Magic Automation Manager?** appears, select **Submit**, then **Finish**. If you closed the prompt, [add the integration manually](04-dashboard.md#41-adding-the-integration).
5. Check that the integration page shows **1.0.0-rc.4**. Open [Magic Home in the sidebar](04-dashboard.md#42-accessing-the-magic-home-dashboard). Select **Areas** and compare the room names with Home Assistant.

**Checkpoint** — The tested installation opened setup immediately without a Core restart. An empty **Magic Boxes** list is normal until a Mini joins the network. If setup stalls, see [installation issues](09-troubleshooting.md#91-installation-issues).

## 3.2 Manual installation

Skip the rest of this chapter if you installed via Marketplace. The following steps apply to a manual ZIP installation only.

### Download the package

For an existing manual install, back up the current integration folder outside `custom_components`, replace only that folder with the verified version, then check configuration and restart. Keep the existing integration entry. If the upgrade fails, restore your backup.

1. Create a backup under **Settings → System → Backups**. Keep a copy you can restore.
2. Open the [v1.0.0-rc.4 release](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/tag/v1.0.0-rc.4) for Mini build 1501.
3. Download [MAM-1.0.0-rc.4.zip](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/download/v1.0.0-rc.4/MAM-1.0.0-rc.4.zip) and [SHA256SUMS](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/download/v1.0.0-rc.4/SHA256SUMS). Skip the automatic source archives. Check the ZIP against the supplied SHA-256 before extracting it. Stop if the hashes differ.

On a Mac, open Terminal, type `shasum -a 256 ` followed by a space, drag the ZIP into the window and press Return. On Windows, open PowerShell, type `Get-FileHash ` followed by a space, drag the ZIP into the window and press Enter. Compare the full hash, ignoring letter case.

### Extract the package

On a Mac, double-click the ZIP in Finder. On Windows, right-click the ZIP, choose **Extract All**, then **Extract**. If your maintainer supplied an extracted directory, open it directly.

Open the extracted folders until you find `custom_components`. Inside it, locate `magic_automation_manager`. Open that folder once to verify that it contains `manifest.json`, then go back one level.

> **Leave this window open.** You will copy the entire **magic_automation_manager** folder in the copy step below. Extracting the ZIP on your computer alone leaves HA unchanged.



### Open the Home Assistant configuration folder

Open a second file window. Your destination is the folder that contains `configuration.yaml`. Leave that file unchanged. If you already have access, go to the copy step below.
1. On Home Assistant OS, go to **Settings → Apps → Install app**. Install **Samba share** if needed. In its **Configuration**, set separate share credentials, enable the **config** share and save. Under **Info**, choose **Start**.
2. Find HA's local address under **Settings → System → Network**. Replace the example address below with yours. Omit browser ports and dashboard paths.
3. On Mac, choose **Finder → Go → Connect to Server** and enter `smb://192.168.1.20/config`. On Windows, enter `\\192.168.1.20\config` in File Explorer's address bar. Sign in with the share credentials.
4. Check for `configuration.yaml`. For HA Container, use the host folder mapped to `/config`. Ask the maintainer to identify it if necessary.

### Copy the integration folder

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



### Restart Home Assistant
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

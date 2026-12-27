# Magic Home · Quick Start
[Full documentation](docs/guide/README.md) · [Troubleshooting and recovery in Chapter 9](docs/guide/09-troubleshooting.md)

Bring your first Home Assistant control to a Magic Box Mini. Start with one room and one lamp. Beacons are optional.

> **Initial Boot** · [Manager v0.0.6](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/tag/v0.0.6) supports unified publishing to [Mini build 803](https://magichomeautomation.github.io/). The Mini reports firmware 0.0.6-dev and uses a laboratory key for OTA updates. Use this pair only for the pilot.

## 1. Prerequisites
Check that you can operate the lamp from Home Assistant (HA) and that it belongs to the right area. Have administrator access, a current HA backup, a configured Mini with power, a phone and private 2.4 GHz Wi-Fi.

## 2. Download and Install
1. Download [MAM-0.0.6.zip](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/download/v0.0.6/MAM-0.0.6.zip) and [SHA256SUMS](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/download/v0.0.6/SHA256SUMS). Verify the checksum and extract the ZIP on your computer. For an upgrade or a HACS installation, follow the illustrated installation guide below.
2. Open the HA folder containing `configuration.yaml`. Create `custom_components` there if needed. Copy the entire extracted `magic_automation_manager` folder into it. Check for `custom_components/magic_automation_manager/manifest.json`. If MAM already exists, stop and check compatibility.
3. Check the HA configuration and restart Home Assistant. Under **Settings → Devices & services → Add integration**, search for **Magic Automation Manager**. Select it, then **Submit → Finish**. Open **Magic Home** in the sidebar and check **Areas**.

[Illustrated installation](docs/guide/03-installation.md) · [Dashboard walkthrough](docs/guide/04-dashboard.md)

## 3. Connect
Tap **Continuar** on the Mini. Scan its QR with your phone and join the temporary Wi-Fi, even without internet. Select the site's Wi-Fi in the portal and enter its password. If needed, open [the setup page](http://172.16.0.1/) while on the temporary network. Wait for **Aguardando adoção**.

## 4. Adopt
Open **Magic Home → Magic Boxes**. Match the Mini's name, choose **Adopt** and wait for **Adopted · Online**. Expand its card and choose **Rename**.

![Adopt the matching Mini](docs/guide/images/adopt.png)

## 5. Publish
Choose **Configure**, expand the room and select the lamp by entity ID. Review the complete selection. **Publish replaces this Mini's permissions.** Choose **Publish** once, keep the Mini powered and wait for matching revisions.

![Example selection with two controls](docs/guide/images/publish.png)

## 6. Use
Tap once to wake. Swipe left or right for another published room. Press **KEY3** or tap the control name to cycle through controls. Check the room and lamp name, operate the lamp once and confirm the physical result. Restore its initial state.

[Learn the gestures](docs/guide/06-controls.md) · [Add automatic room selection](docs/guide/07-location.md)

[Manager license](LICENSE) · [Brand guidelines](TRADEMARKS.md)

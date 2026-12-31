# Magic Home · Quick Start

[Help & Support](https://github.com/mraquino007/magic-automation-manager-ha-release/issues/new/choose) · Report a bug, ask a question or request a feature on GitHub.

[Full documentation](docs/guide/README.md) · [Troubleshooting and recovery in Chapter 9](docs/guide/09-troubleshooting.md)

> **Public release candidate · RC4** — For testing with Mini build 1501. Firmware OTA is unavailable. Back up Home Assistant before installation.

Bring your first Home Assistant control to a Magic Box Mini. Start with one room and one lamp. Beacons are optional.

> **[Manager v1.0.0-rc.4](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/tag/v1.0.0-rc.4) and Mini 1.0.0 (build 1501)** · [USB installer for a new board](https://magichomeautomation.github.io/). Already see **Continue** or **Awaiting adoption**? Skip USB. Keep configured Minis paired. Installing the Manager does not update the firmware.

## 1. Prerequisites
Use Home Assistant (HA) 2026.11 or later with administrator access and a current backup. Assign a working lamp or a [virtual test light](docs/guide/virtual-light.md) to a room. Connect the Mini to private 2.4 GHz Wi-Fi on the same IPv4 subnet as HA.

**Starting with a bare board?** [Check the model and install the firmware](https://magichomeautomation.github.io/guide.html#board) using desktop Chrome and a USB data cable. Have your phone ready for Wi-Fi setup.

## 2. Install the Manager
1. As an administrator, open **Settings → Marketplace → Add from link**. Review the community warning and reopen **Add from link** if needed. Paste `https://github.com/mraquino007/magic-automation-manager-ha-release` and select **Add**.
2. If prompted, connect GitHub using the temporary code at [github.com/login/device](https://github.com/login/device). Return to Marketplace and find **Magic Automation Manager**.
3. Open **Settings → Devices & services → Marketplace** and select the repository device. Enable its **Pre-release** entity, then turn the switch on. Return to Marketplace and select **v1.0.0-rc.4**. If it is unavailable, use the manual ZIP method below. Do not install v0.0.7 for build 1501.
4. Verify **mraquino007** and **v1.0.0-rc.4**. Choose **Install**, confirm, then select **Submit → Finish**. Open **Magic Home → Areas** and check your rooms.

[Marketplace walkthrough](docs/guide/03-installation.md) · [Manual ZIP installation](docs/guide/03-installation.md#32-manual-installation) · [Dashboard walkthrough](docs/guide/04-dashboard.md)

## 3. Connect
Tap **Continue** (803 shows **Continuar**) on the Mini. Scan its QR with your phone and join the temporary Wi-Fi, even without internet. Select the site's Wi-Fi in the portal and enter its password. If needed, open [the setup page](http://172.16.0.1/) while on the temporary network. Wait for **Awaiting adoption** (803 shows **Aguardando adoção**).

## 4. Adopt
Open **Magic Home → Magic Boxes**. Match the Mini's name, choose **Adopt** and wait for **Adopted · Online**. Expand its card and choose **Rename**.

![Adopt the matching Mini](docs/guide/images/qa-discover.jpg)

## 5. Publish
Choose **Configure**, expand the room and select the lamp by entity ID. Review the complete selection. **Publish replaces this Mini's permissions.** Choose **Publish** once, keep the Mini powered and wait for matching revisions.

![Example selection with two controls](docs/guide/images/qa-ready.jpg)

## 6. Use
Tap once to wake. Swipe left or right for another published room. Press **KEY3** or tap the control name to cycle through controls. Check the room and lamp name, operate the lamp once and confirm the change in Home Assistant. Restore its initial state.

[Learn the gestures](docs/guide/06-controls.md) · [Add automatic room selection](docs/guide/07-location.md)

[Manager license](LICENSE) · [Brand guidelines](TRADEMARKS.md)

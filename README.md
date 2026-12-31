# Magic Home · Quick Start

[Help & Support](https://github.com/mraquino007/magic-automation-manager-ha-release/issues/new/choose) · Report a bug, ask a question or request a feature on GitHub.

> **New board or Mini build 1501?** Start with the [RC4 illustrated guide](https://github.com/mraquino007/magic-automation-manager-ha-release/blob/v1.0.0-rc.4/docs/guide/README.md) and [Manager 1.0.0 RC4](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/tag/v1.0.0-rc.4). The [USB installer](https://magichomeautomation.github.io/) now installs build 1501. Skip flashing if your Mini already shows **Continue** or **Awaiting adoption**.
>
> The instructions below cover the earlier Initial Boot pilot with Manager 0.0.7 and Mini builds 803 and 1002.

[Full documentation](docs/guide/README.md) · [Troubleshooting and recovery in Chapter 9](docs/guide/09-troubleshooting.md)

Bring your first Home Assistant control to a Magic Box Mini. Start with one room and one lamp. Beacons are optional.

> **Initial Boot** · [Manager v0.0.7](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/tag/v0.0.7) supports Mini 803 (Portuguese) and 1002 (English). The Mini reports firmware 0.0.6-dev and uses a laboratory key for OTA updates. Use this combination only for the pilot. Keep an existing Mini paired and skip USB installation. This download does not update device firmware.

## 1. Prerequisites
Use Home Assistant (HA) 2026.11 or later with administrator access and a current backup. Assign a working lamp or a [virtual test light](docs/guide/virtual-light.md) to a room. Connect the Mini to private 2.4 GHz Wi-Fi on the same IPv4 subnet as HA.


## 2. Install the Manager
1. As an administrator, open **Settings → Marketplace → Add from link**. Review the community warning and reopen **Add from link** if needed. Paste `https://github.com/mraquino007/magic-automation-manager-ha-release` and select **Add**.
2. If prompted, connect GitHub using the temporary code at [github.com/login/device](https://github.com/login/device). Return to Marketplace and find **Magic Automation Manager**.
3. Verify **mraquino007** and **v0.0.7**. Choose **Install**, confirm, then select **Submit → Finish**. Open **Magic Home → Areas** and check your rooms.

[Marketplace walkthrough](docs/guide/03-installation.md) · [Manual ZIP installation](docs/guide/03-installation.md#32-manual-installation) · [Dashboard walkthrough](docs/guide/04-dashboard.md)

## 3. Connect
Tap **Continue** (803 shows **Continuar**) on the Mini. Scan its QR with your phone and join the temporary Wi-Fi, even without internet. Select the site's Wi-Fi in the portal and enter its password. If needed, open [the setup page](http://172.16.0.1/) while on the temporary network. Wait for **Awaiting adoption** (803 shows **Aguardando adoção**).

## 4. Adopt
Open **Magic Home → Magic Boxes**. Match the Mini's name, choose **Adopt** and wait for **Adopted · Online**. Expand its card and choose **Rename**.

![Adopt the matching Mini](docs/guide/images/adopt.png)

## 5. Publish
Choose **Configure**, expand the room and select the lamp by entity ID. Review the complete selection. **Publish replaces this Mini's permissions.** Choose **Publish** once, keep the Mini powered and wait for matching revisions.

![Example selection with two controls](docs/guide/images/publish.png)

## 6. Use
Tap once to wake. Swipe left or right for another published room. Press **KEY3** or tap the control name to cycle through controls. Check the room and lamp name, operate the lamp once and confirm the change in Home Assistant. Restore its initial state.

[Learn the gestures](docs/guide/06-controls.md) · [Add automatic room selection](docs/guide/07-location.md)

[Manager license](LICENSE) · [Brand guidelines](TRADEMARKS.md)

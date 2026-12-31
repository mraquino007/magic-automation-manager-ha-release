# 9. Troubleshooting and Recovery

## 9.1 Installation Issues

**Marketplace cannot find the Manager.** Add the [repository link](03-installation.md#31-install-from-marketplace) before searching. If the first-use warning returns you to the catalog, open **Add from link** again. Check that GitHub is connected. If the code expired, start the connection again and use the new code.

**Marketplace says Installed but Magic Home is missing.** Check **Settings → Devices & services**. If the Manager has no entry, [finish setup](04-dashboard.md#41-adding-the-integration). Otherwise reopen the sidebar and reload the browser once. Keep the existing entry and its bindings.

**Manual ZIP installation**

**Symptom** — Magic Automation Manager is missing from Add integration or HA fails to restart.

**Possible causes** — The ZIP is still compressed, the directory is nested twice, files are missing or the package is incompatible.

**Resolution** — Check `/config/custom_components/magic_automation_manager/manifest.json` and the Core logs. Verify the package origin. After a failed first install, move only the newly added folder outside `custom_components`. For an upgrade, restore the previous compatible folder. Validate before restarting and keep the existing HA entry. If you cannot access HA, ask the maintainer to recover it from backup.

**Expected result** — HA starts normally. With the correct files installed, MAM appears in Add integration or in the existing integrations list.

## 9.2 Wi-Fi Connectivity Issues

**Symptom** — The setup page never opens or the Mini keeps asking for Wi-Fi.

**Possible causes** — Your phone left the temporary network, the password was rejected or the selected network is incompatible.

**Resolution** — Join the current QR network again. Stay connected without internet and open [the local portal](http://172.16.0.1/). Select a 2.4 GHz personal network. Check the password privately and confirm DHCP is available.

**Expected result** — The temporary network closes and the Mini waits for adoption.

## 9.3 Discovery and Adoption Issues

**The Mini is waiting for adoption but the list is empty.** Manager v1.0.0-rc.4 checks the advertised IPv4 address against the enabled Home Assistant interfaces. Forwarding mDNS between VLANs and allowing HTTP alone will not make a Mini on a different subnet eligible.

1. Compare the Mini’s DHCP lease with **Settings → System → Network** in Home Assistant. Use the subnet prefix when comparing addresses.
2. If the Mini joined the wrong network, wake it. Hold **Awaiting adoption** (**Aguardando adoção** on 803) for three seconds, then release. Scan the new QR code and choose a 2.4 GHz network on the Home Assistant subnet. Leave the reset control alone.
3. If the subnet matches, check wireless client isolation and the [local network requirements](02-preparation.md#22-network-requirements). Return to **Magic Home → Magic Boxes** and wait for **Available**.


**Symptom** — The Mini is missing, marked unavailable or adoption does not finish.

**Possible causes** — Network isolation, failed identity checks, incompatible firmware or a previous binding.

**Resolution** — Compare the physical name, confirm the LAN and ask the network administrator to check mDNS and both ports in Chapter 2. Retry an incomplete adoption from the original Manager. For conflicting identities or another owner, stop and ask the maintainer to verify the binding.

**Expected result** — One matching device appears and reaches **Adopted · Online**.



## 9.4 Missing Areas or Entities

**Symptom** — The room is missing or a device is absent from Configure.

**Possible causes** — An entity overrides its device's area, is disabled, belongs to a group or lacks a required capability.

**Resolution** — In HA, inspect both device and entity area assignments. Test the exact entity, check availability and compare its capabilities with section 2.4. Open the intended Mini's Configure screen for lighting. Refresh after recording draft changes.

**Expected result** — Each eligible output appears under the intended room.

## 9.5 Configuration and Publishing Issues

**Symptom** — Only Apply appears, publication fails or revisions do not match.

**Possible causes** — Wrong Manager package, changed inventory, excessive selection size or an interrupted restart.

**Resolution** — Verify package origin before making changes. Reopen **Configure → Refresh** and inspect the active selection. Check the totals and shorten long names. The encoded limits are 8,192 bytes for the profile, 4,128 for layout and 12,032 combined. If the previous selection returned, review it before retrying. If neither revision is confirmed, stop and record both numbers.

**Previous controls restored. Review and try again.** Wait until the pending operation has ended. Refresh, reopen **Configure**, recheck the entire selection and publish once. If the message returns, record both revisions and the last sync time before further changes.

**Expected result** — The intended controls appear and both revisions match for that Mini.

## 9.6 Indoor Location Issues

**Symptom** — The Mini stays on Finding room..., switches late or picks the wrong room.

**Possible causes** — Manual selection, wrong transmitted UUID, duplicate identifiers, missing map or overlapping signals.

**Resolution** — Check **AUTO** on the main page. Compare each beacon's actual broadcast with the saved UUID, Major and Minor. Verify the room was included and republish changed mappings. Repeat the walk in Chapter 7 before tuning power.

**Expected result** — The displayed room follows the walk in both directions. Use manual room selection until this is reliable.



## 9.7 Unresponsive Controls

**Symptom** — The button is disabled, a temperature option is missing or an appliance ignores a request.

**Possible causes** — Stale state, unsupported metadata, a missing permission or an infrared transmitter that cannot reach the appliance.

**Resolution** — Verify the room and control name. Check the active selection and the entity in HA. Confirm supported modes, units and limits. Check the infrared path. With permission, try one command in HA and observe the equipment directly.

**Expected result** — The intended appliance responds once and the screens agree with the physical result.

## 9.8 Synchronization Issues

**Symptom** — The timer appears idle after reconnection or the screen shows an old state.

**Possible causes** — Lost Wi-Fi, a stale report, an absent timer association or an HA interruption.

**Resolution** — Check the actual timer and end time in HA before starting again. Wait for fresh contact and sync times. Reopen Timer in the same room. For failed shutdown, have the maintainer check the dedicated timer's `timer.finished` automation and its target. [Home Assistant may miss an expiry during downtime](https://www.home-assistant.io/integrations/timer/).

**Expected result** — A running timer resumes with the remaining time. HA can turn off the appliance while the Mini is offline if HA and its automation remain available. Never rely on this timer for safety.

## 9.9 Firmware Update and Recovery Issues

**Symptom** — Update history shows an uncertain result or the old build returns.

**Possible causes** — Transfer interruption, incompatible layout or automatic rollback after startup failure.

**Resolution** — Keep power connected. Record the update result and ask the maintainer to verify the running image and recovery path. Avoid repeated uploads, factory resets and unverified USB images.

**Expected result** — A known working image starts, adoption remains intact and the expected profile synchronizes.



## 9.10 Battery and Charging Issues

**Symptom** — The display is dark or the panel shows a disconnected Mini and an old battery percentage.

**Possible causes** — Display sleep, discharged battery, an unreliable cable or a stale report.

**Resolution** — Wake the screen once. Connect a known working USB power source and cable. Allow time to charge, then compare the on-device indication with fresh timestamps in MAM. If the device still does not start, arrange hardware service.

**Expected result** — The Mini wakes, rejoins Wi-Fi and reports current readings without a new adoption.

## 9.11 Collecting Diagnostic Information

**Symptom** — The problem returns or only one of two Minis is affected.

**Possible causes** — A device-specific profile, room mapping, build or intermittent connection.

**Resolution** — Record a short example while the issue is visible. Copy the following fields into your service notes.
- Local date, time and time zone.
- HA Core version, Manager package origin and confirmed Mini build.
- A neutral device nickname, selected room, Manual or AUTO and control type.
- Applied and Manager revisions, last contact, last sync and battery status.
- What you tried, what you expected and what the appliance actually did.

**Expected result** — A reviewer can identify the affected step and compare readings without receiving private configuration data.

## 9.12 Getting Support

**Symptom** — The expected result is still missing after the relevant checks.

**Possible causes** — A site, hardware or software issue that requires access to the installation.

**Resolution** — Open [Help & Support](https://github.com/mraquino007/magic-automation-manager-ha-release/issues/new/choose) and choose **Report a Bug**, **Ask a Question** or **Request a Feature**. GitHub issues are public. Remove passwords, tokens, QR codes, addresses, device identifiers and personal details. Do not attach raw logs or backups.

**Expected result** — The maintainer has a reproducible report and can propose a targeted recovery step before anyone erases data or changes firmware.

[Previous](08-management.md) · [Contents](README.md)

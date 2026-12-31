# 8. Managing Your Magic Boxes

## 8.1 Managing Multiple Magic Boxes

Expand one card at a time. Each Mini has its own selection and revision. To share the bedside lamp, select it on both Minis. To keep a bathroom light exclusive, select it only on the intended Mini. Check both devices after publishing.

The tested Mini allows 16 rooms, 8 controls per room and 32 controls in total. Labels must fit 64 UTF-8 bytes. Two Minis were tested together. These device limits do not establish the capacity of an HA installation.

## 8.2 Monitoring Device Status

Open the device card. Check **Adopted · Online**, battery, charging and Wi-Fi. Compare the selected room and Manual or AUTO mode with the device in your hand.

![Expanded card with matching revisions and example readings](images/qa-applied.jpg)

## 8.3 Understanding Device Diagnostics

**Last contact** tells you when MAM heard from the Mini. **Last sync** tells you when state was synchronized. Before the first publication, check that **Last contact** advances. **Last sync** can remain **Not confirmed** until controls are configured and synchronized. Treat stale readings as historical, even if Wi-Fi says Connected.

**Applied revision** is what the Mini reports. **Manager revision** is what MAM expects. Compare these two numbers within the same card. Two different Minis can have different revision numbers.



## 8.4 Renaming a Magic Box

Expand the card, choose **Rename** and save the new name. Reopen the card to confirm it. Renaming the controller leaves the HA room assignments unchanged.

## 8.5 Modifying and Republishing Controls

Open **Configure** and compare the selections with the owner's request. Keep everything that should remain. If an item is missing, restore it in HA or deliberately choose **Remove from selection**. Refresh only after noting any unsaved changes. Publish once and compare revisions.

After replacing an entity, verify the new ID, test it in HA and select it explicitly. Check other Minis that previously used the old entity.

## 8.6 Understanding Firmware Updates (OTA)

An over-the-air firmware update replaces the application over Wi-Fi. Routine changes to rooms, controls and their order use **Publish**. They do not require a firmware update.

Mini build 1501 displays **1.0.0** and trusts the production OTA key. This Manager package ships with no authorized OTA downloads. Keep configured devices paired. Never erase a device to update it.

The following older builds display **0.0.6-dev**. Ask the maintainer to verify the exact build, firmware image and storage layout before any update.
- **704** — unified controls work. The old update receiver cannot service a unified profile. Arrange compatible USB service.
- **801** — factory layout with USB updates only.
- **802** — dual-slot receiver tested with a signed update to **803** through MAM.
- **803** — verified working image after the recovery test. Keep this installation if already configured.
- **1002** — English pilot interface. Manager v1.0.0-rc.3 retains support for 803 and 1002. No OTA package is included.

The unified editor has no general firmware upload button. Arrange service with the maintainer. Check the target Mini, signed package and recovery plan before administrator confirmation. Keep power and Wi-Fi stable through restart.

## 8.7 Reviewing Update History

Open **Update history**. Match the device, time and result to the planned update. After restart, confirm the active build with the maintainer, compare revisions and check the controls. An uncertain result can indicate an automatic return to the previous image. Avoid repeated attempts.



## 8.8 Removing a Magic Box

Use **Remove** when the owner wants to retire or reassign a controller. Confirm the physical device before proceeding. To change just one control, edit the selection instead.
1. Keep the intended Mini online. Expand its card and select **Remove**. Read and confirm the removal prompt.
2. MAM revokes access and requests that the Mini erase its binding and Wi-Fi credentials. Wait for the welcome screen with **Continue**.
3. If the Mini was offline, local revocation cannot confirm physical erasure. Keep the device with you and follow 8.9.

> **Protect the other controllers.** Deleting the entire HA integration removes Manager bindings, context and audit data. Release individual Minis before retiring the integration.

## 8.9 Performing a Factory Reset

A reset erases the Mini's saved network and adoption credentials. Use it only with the owner's approval. Restarting the Mini or charging a flat battery does not require this step.
1. Wake the screen. Hold the hat on the welcome screen or the upper-left corner on the main control screen for five seconds. Release when the confirmation appears.
2. Tap **Cancel** to stop. To proceed, wait three seconds for **Erase and restart** to become available. Tap it once.

![Reset confirmation after the delay](images/reset-ready.png) ![Welcome screen after reset](images/welcome.png)


3. Keep power connected. Verify **Continue** on the device. Only then choose **Confirm reset** if MAM offers it. To reassign the Mini, start again at [Chapter 5](05-adoption.md).

[Previous](07-location.md) · [Contents](README.md) · [Next](09-troubleshooting.md)

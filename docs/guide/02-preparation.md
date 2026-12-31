# 2. Before You Begin

> **New board or Mini build 1501?** Start with the [RC3 illustrated guide](https://github.com/mraquino007/magic-automation-manager-ha-release/blob/v1.0.0-rc.3/docs/guide/README.md) and [Manager 1.0.0 RC3](https://github.com/mraquino007/magic-automation-manager-ha-release/releases/tag/v1.0.0-rc.3). The [USB installer](https://magichomeautomation.github.io/) now installs build 1501. Skip flashing if your Mini already shows **Continue** or **Awaiting adoption**.
>
> The instructions below cover the earlier Initial Boot pilot with Manager 0.0.7 and Mini builds 803 and 1002.

## 2.1 Home Assistant Requirements

Open Home Assistant and operate one device you intend to use. Check that the physical device responds. If you have no lamp yet, [create a virtual test light](virtual-light.md) on a test installation.

This guide uses a guest room lamp as the first example. A working cooling unit is another option.

In HA, a room is an **area**. An **entity** is one controllable function, such as `light.bedside`. A single piece of equipment may expose several entities. Give each a descriptive name and assign it to the correct area.

The illustrated installation uses Home Assistant Core 2026.12.2 in English. Menu labels may vary. Use one running HA instance and one MAM entry for this setup.

> **Check the package before you begin.** Use Manager v0.0.7 with Mini 803 or 1002. The older v0.0.5 release lacks unified control publishing.

## 2.2 Network Requirements

Use a private network with 2.4 GHz WPA2 or WPA3 Personal Wi-Fi and automatic IP assignment (DHCP). After QR setup, the Mini must be on the same IPv4 subnet as an enabled Home Assistant network interface. A wired Home Assistant and a wireless Mini can share this subnet. For example, with a /24 prefix, 192.168.10.20 and 192.168.10.30 share a subnet. A phone temporarily joins the Mini’s setup network during onboarding. A guest network that isolates devices can prevent discovery.

If a network administrator manages the site, ask them to allow local mDNS discovery for `_magicbox._tcp.local.` and connections from HA to the Mini on TCP 8080 for identification and 8443 for authenticated operations. Keep these ports private.

## 2.3 Supported Hardware

Use a Mini with compatible firmware already installed. The tested board is the Waveshare ESP32-S3-Touch-AMOLED-2.16 with a 480 × 480 display, 16 MiB flash and 8 MiB PSRAM. Have a USB power cable and a phone with a QR scanner nearby.




## 2.4 Supported Entities and Capabilities

**Lighting.** Choose a single enabled `light` or `switch` in the intended area. It must report on or off and support both actions. The Mini offers on/off. Groups and unavailable entities are excluded. Confirm what a switch actually powers before granting access.

**Air conditioning.** Choose a `climate` entity that supports cooling and off. Temperature adjustment depends on valid limits, step size and unit information. Fan speed depends on the choices HA reports. Heating is outside this workflow.

**Temperature units.** SmartIR profile 91800 supports Celsius only. Fahrenheit requires an integration with a verified native unit and conversion path. Changing the display preference in HA alone cannot establish that support.

**Timed shutdown.** An existing link between the appliance and an HA timer can carry over. Ask the maintainer to check the timer and shutdown automation before you offer this feature. The selection screen cannot create either one.

### Example with a Broadlink RM4 and SmartIR

Already controlling the AC through a compatible climate integration? Keep it and skip to the room assignment below. The following example describes the infrared setup used in our two-room test.

1. Add the RM4 to Home Assistant using the [Broadlink integration](https://www.home-assistant.io/integrations/broadlink/). Position it where its infrared signal reaches the intended indoor unit. Under **Settings → Devices & services → Entities**, find the RM4 remote, for example `remote.study_rm4`.
2. Follow the [SmartIR climate instructions](https://github.com/smartHomeHub/SmartIR/blob/master/docs/CLIMATE.md) to install SmartIR and select a device code for your exact AC and controller. Set `controller_data` to the RM4 remote entity ID. The test home used a custom Celsius profile, `91800`. That profile is specific to those units and is not bundled with MAM.
3. For two units, give each climate entry a unique ID and its own room's controller. If using YAML, put both entries in a single `climate:` list. Back up the configuration, check it before restarting and follow the integration's setup instructions.
4. Assign the resulting climate entity, for example `climate.study`, to **Study** in Home Assistant. With cooling running, change the target one step and verify the correct physical unit responds. Restore the previous setting. An infrared command can update the displayed state even when the unit misses the signal.
5. In **Magic Home → Areas**, confirm the AC appears in **Study**. After adoption, choose `climate.study` under **Magic Boxes → Configure → Study**, keep the other desired controls selected and publish. The Mini needs the climate entity only. The RM4 stays under Home Assistant's control.

## 2.5 Required Access and Permissions

Use an HA administrator account for installation, adoption and publication. You also need access to the HA configuration folder and permission to restart HA. Arrange a time when automations can pause.

Ask the owner which outputs each Mini may operate. Selecting a switch grants access when you publish. Confirm permission before testing an appliance or removing an existing Mini.

## 2.6 Pre-installation Checklist
- [ ] HA opens and the target device responds to HA.
- [ ] The area, entity ID and actual output match.
- [ ] You have confirmed Manager v0.0.7 and Mini 803 or 1002.
- [ ] You have administrator access, a current restorable backup and a restart window.
- [ ] The Mini has power. Your phone can join the site's 2.4 GHz network.
- [ ] You know which control to test and how to restore its initial state.

> You can complete the first control test without an iBeacon. Add automatic room selection after manual operation works.

[Previous](01-intro.md) · [Contents](README.md) · [Next](03-installation.md)

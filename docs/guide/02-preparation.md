# 2. Before You Begin

## 2.1 Home Assistant Requirements

Open Home Assistant and operate one device you intend to use. Check that the physical device responds. This guide uses a guest room lamp as the first example. A working cooling unit is another option.

In HA, a room is an **area**. An **entity** is one controllable function, such as `light.bedside`. A single piece of equipment may expose several entities. Give each a descriptive name and assign it to the correct area.

The illustrated installation uses Home Assistant Core 2026.12.2 in English. Menu labels may vary. Use one running HA instance and one MAM entry for this setup.

> **Check the package before you begin.** This edition covers Sprint 008 with unified publishing. Both the development component and the older public v0.0.5 ZIP display 0.0.5. Only use the matching Sprint 008 component supplied by your maintainer. The older ZIP lacks this workflow.

## 2.2 Network Requirements

Use a private network with 2.4 GHz WPA2 or WPA3 Personal Wi-Fi and automatic IP assignment (DHCP). Keep your phone, Mini and HA on the same local network during setup. A guest network that isolates devices can prevent discovery.

If a network administrator manages the site, ask them to allow local mDNS discovery for `_magicbox._tcp.local.` and connections from HA to the Mini on TCP 8080 for identification and 8443 for authenticated operations. Keep these ports private.

## 2.3 Supported Hardware

Use a Mini with compatible firmware already installed. The tested board is the Waveshare ESP32-S3-Touch-AMOLED-2.16 with a 480 × 480 display, 16 MiB flash and 8 MiB PSRAM. Have a USB power cable and a phone with a QR scanner nearby.

A bare board needs preparation by the hardware maintainer. See [Chapter 8](08-management.md) for the tested builds. The firmware version alone cannot identify the memory layout.



## 2.4 Supported Entities and Capabilities

**Lighting.** Choose a single enabled `light` or `switch` in the intended area. It must report on or off and support both actions. The Mini offers on/off. Groups and unavailable entities are excluded. Confirm what a switch actually powers before granting access.

**Air conditioning.** Choose a `climate` entity that supports cooling and off. Temperature adjustment depends on valid limits, step size and unit information. Fan speed depends on the choices HA reports. Heating is outside this workflow.

**Temperature units.** SmartIR profile 91800 supports Celsius only. Fahrenheit requires an integration with a verified native unit and conversion path. Changing the display preference in HA alone cannot establish that support.

**Timed shutdown.** An existing link between the appliance and an HA timer can carry over. Ask the maintainer to check the timer and shutdown automation before you offer this feature. The selection screen cannot create either one.

## 2.5 Required Access and Permissions

Use an HA administrator account for installation, adoption and publication. You also need access to the HA configuration folder and permission to restart HA. Arrange a time when automations can pause.

Ask the owner which outputs each Mini may operate. Selecting a switch grants access when you publish. Confirm permission before testing an appliance or removing an existing Mini.

## 2.6 Pre-installation Checklist
- [ ] HA opens and the target device responds to HA.
- [ ] The area, entity ID and actual output match.
- [ ] The maintainer has confirmed the Manager package and Mini build.
- [ ] You have administrator access, a current restorable backup and a restart window.
- [ ] The Mini has power. Your phone can join the site's 2.4 GHz network.
- [ ] You know which control to test and how to restore its initial state.

> You can complete the first control test without an iBeacon. Add automatic room selection after manual operation works.

[Previous](01-intro.md) · [Contents](README.md) · [Next](03-installation.md)

# 4. Getting Started with Magic Automation Manager

[Help & Support](https://github.com/mraquino007/magic-automation-manager-ha-release/issues/new/choose) · Report a bug, ask a question or request a feature on GitHub.

## 4.1 Adding the Integration

Already selected **Finish** in Marketplace? Go straight to [the dashboard](#42-accessing-the-magic-home-dashboard). Use the steps below after a ZIP installation or if you dismissed the setup prompt.

1. Sign in as an administrator. Under **Settings**, open **Devices & services**.

![Find Devices and services](images/settings.png)


2. On the **Integrations** tab, select **Add integration**.

![Add integration](images/integrations.png)


3. Search for **Magic Automation Manager** and select the matching result.

![Search for Magic Automation Manager](images/search.png)


4. Choose **Submit**. When HA reports success, select **Finish**.

![Confirm setup](images/setup.png) ![Finish setup](images/success.png)

If HA already lists the integration, open the existing entry. MAM supports one entry per installation.



## 4.2 Accessing the Magic Home Dashboard

Find the hat with rabbit ears in the HA sidebar. Choose **Magic Home**. On narrow screens, open the sidebar menu first. Reload the browser once if the new item is missing.

![The Magic Home dashboard in a demonstration installation](images/qa-home.jpg)

## 4.3 Understanding the Dashboard

**Magic Boxes** lists discovered and adopted controllers. This is where you choose a Mini, check its status and open its configuration. The installation UUID is used later for automatic room selection.

**Areas** shows the rooms HA knows about and their available context. An empty Magic Boxes list is normal until you connect a Mini.

## 4.4 Reviewing Areas and Supported Entities

Open **Areas** and expand the guest room. Compare the name with **Settings → Areas, labels & zones** in HA. Check the climate inventory if the room has an air conditioner.

Choose **View lighting by area** to check eligible lights and switches. If you see **No eligible lighting outputs**, check the entity’s area, availability and on/off capabilities in Home Assistant. After adoption, select the controls for this Mini under **Magic Boxes → Configure**.

## 4.5 Verifying the Installation

Switch between **Magic Boxes** and **Areas**. Both should open without a persistent loading message. Confirm your target area exists. If it is missing, fix the HA assignment before pairing. If no Mini has been connected yet, continue to Chapter 5.

[Previous](03-installation.md) · [Contents](README.md) · [Next](05-adoption.md)

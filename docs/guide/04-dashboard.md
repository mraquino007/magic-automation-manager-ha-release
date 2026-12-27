# 4. Getting Started with Magic Automation Manager

## 4.1 Adding the Integration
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

![Magic Home in the HA sidebar with an empty inventory](images/home.png)

## 4.3 Understanding the Dashboard

**Magic Boxes** lists discovered and adopted controllers. This is where you choose a Mini, check its status and open its configuration. The installation UUID is used later for automatic room selection.

**Areas** shows the rooms HA knows about and their available context. An empty Magic Boxes list is normal until you connect a Mini.

## 4.4 Reviewing Areas and Supported Entities

Open **Areas** and expand the guest room. Compare the name with **Settings → Areas, labels & zones** in HA. Check the climate inventory if the room has an air conditioner.

For lamps and switches, use **Magic Boxes → Configure** after adoption to check eligibility. The climate list in Areas only covers part of the available controls.

## 4.5 Verifying the Installation

Switch between **Magic Boxes** and **Areas**. Both should open without a persistent loading message. Confirm your target area exists. If it is missing, fix the HA assignment before pairing. If no Mini has been connected yet, continue to Chapter 5.

[Previous](03-installation.md) · [Contents](README.md) · [Next](05-adoption.md)

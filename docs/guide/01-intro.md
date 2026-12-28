# 1. What is Magic Home?

## 1.1 Welcome to Magic Home

*Technology that feels like magic.*

Imagine walking into the guest room and picking up a small controller. The room name appears above the temperature. A single press takes you to the bedside lamp. You can leave your phone on the nightstand.

Magic Home brings selected Home Assistant devices onto a handheld controller called a Magic Box. As the installer, you decide which rooms and controls each person can reach. This guide takes you from a working Home Assistant installation to a first working control.

## 1.2 One controller. Multiple environments.

In the guest room, air conditioning might come first and lighting second. In the study, the same controller might offer only a desk lamp. A guest can change rooms by swiping. With optional beacons, the controller can also follow them from room to room.

![Climate and lighting on a Mini](images/shared-climate.png) ![Lighting selected](images/shared-lamp.png)

## 1.3 The Magic Home Ecosystem
- **Home Assistant (HA)** connects to your equipment. It knows which room a device belongs to and reports its state.
- **Magic Automation Manager (MAM)** is the integration you install in HA. Its **Magic Home** dashboard lets you pair controllers and send them a selection of controls.
- **Magic Box** displays that selection. When someone taps a control, HA carries out the request and reports the result.
- **iBeacons** are optional Bluetooth transmitters. The Mini uses their signals to choose a room.



## 1.4 Meet the Magic Box Family

**Mini** is the handheld touchscreen covered here. It combines touch gestures with a physical button for moving between controls. **Remote** and **Touch** are planned members of the family. Their hardware, limits and setup procedures are outside this edition.

## 1.5 Designed for Your Home

You can give two Minis access to the same lamp while reserving the air conditioner for just one. Changing that selection leaves the firmware in place.

The Mini and MAM communicate over your local network. The Mini can show its saved layout without internet access. Live commands need a working connection to HA, and some equipment integrations may depend on cloud services. The Mini chooses its room locally when you use beacons.

## 1.6 The Integration Journey

Follow the steps in order. If you already have Magic Home, start by checking the installed package in Chapter 2.

[**01** · Start with a working Home Assistant installation](02-preparation.md)<br>
↓<br>
[**02** · Add the Manager repository in Marketplace](03-installation.md)<br>
↓<br>
[**03** · Install and set up the integration](03-installation.md)<br>
↓<br>
[**04** · Open Magic Home](04-dashboard.md)<br>
↓<br>
[**05** · Review areas and supported entities](04-dashboard.md)<br>
↓<br>
[**06** · Discover available Magic Boxes](05-adoption.md)<br>
↓<br>
[**07** · Adopt a Magic Box](05-adoption.md)<br>
↓<br>
[**08** · Select and publish controls](06-controls.md)<br>
↓<br>
[**09** · Start using your Magic Box](06-controls.md)<br>

[Contents](README.md) · [Next](02-preparation.md)

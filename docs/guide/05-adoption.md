# 5. Connect and adopt your Mini

**Mini 1.0.0 · build 1501** · Illustrations from earlier English builds show sample devices. Follow the version numbers in this guide.

By the end of this chapter, your Mini should appear as **Adopted · Online** in Home Assistant. You can do this without a beacon. Keep your phone nearby and sign in to Home Assistant as an administrator.

## 5.1 Start at the welcome screen

**Already see the hat and Continue?** Skip firmware installation. If the screen is asleep, tap once to wake it. Tap **Continue** to begin.

**Blank board?** Follow [section 2.3](02-preparation.md#23-supported-hardware) first.

![A top hat above the Continue button on the welcome screen](images/welcome.png)

If the Mini already says **Awaiting adoption**, skip to step 5.4. If it says **Adopted**, check which Manager owns it before making changes. Resetting it erases the connection.

## 5.2 Join the temporary network

Scan the QR code **on your Mini** with your phone. Accept the invitation to join its temporary Wi-Fi network. Stay connected if the phone warns that the network has no internet access.

![Set up Wi-Fi screen with a simulated QR code and a Back button](images/network.png)

The setup session stays open when the screen sleeps. Keep your QR code private. Tapping **Back** ends the session. If you start over, scan the new code.

## 5.3 Connect to your home Wi-Fi

On your phone, look for **Choose a Wi-Fi network**. If the portal does not open, stay on the temporary network and open [the local setup page](http://172.16.0.1/).

![Select a supported 2.4 GHz network on the same subnet as Home Assistant.](images/qa-networks.jpg)

Choose a 2.4 GHz network on the same IPv4 subnet as Home Assistant. Enter the password on your phone and tap **Connect**.

![Check the selected network, enter its password on your phone and tap Connect.](images/qa-connect.jpg)

### If the password fails

![Check password appears beneath the QR code when the network rejects the password](images/password.png)

Read the message on the phone and on the Mini. Select the same network again and re-enter its password. No reset is necessary. If your phone has rejoined the home network, scan the current QR again.

If the network is missing, choose **Refresh list**. A network marked **Unsupported** cannot be selected. Ask the installer for a compatible 2.4 GHz network.

![If the password fails, select the network again and retry.](images/qa-retry.jpg)

## 5.4 Find your Mini

When the connection succeeds, the temporary network closes. Return your phone to its usual Wi-Fi. The Mini should show **Awaiting adoption**. If you connected to the wrong network, follow the three-second hold instruction on that screen to reopen setup.

![Mini waiting for adoption with its device name above two arrows](images/connected.png)

Open **Magic Home → Magic Boxes → Discovered Magic Boxes**. Match the full name on the Mini to a row marked **Available**. If nothing appears, check the Mini and Home Assistant subnets before resetting anything.

![Available and Adopt on the matching Mini](images/qa-discover.jpg)

## 5.5 Adopt the matching device

Select **Adopt** once. Wait for **Adopted** with a check mark on the Mini and **Adopted · Online** in Magic Home.

![A green check mark beside Adopted confirms the link](images/adopted.png)

![The adopted Mini shows Adopted · Online](images/qa-adopted.jpg)

If the row shows **Found**, **Conflict** or **Reported as managed elsewhere**, stop and check the device identity and firmware compatibility before trying again.

## 5.6 Name the Mini

Renaming is optional. Expand the card and choose **Rename** if you want a friendly name. Give it a name you can recognize when you move between rooms, such as **Guest Mini**.

![Rename sits between Configure and Remove.](images/qa-actions.jpg)

## 5.7 Verify the connection

If **Device readings unavailable** appears immediately after adoption, give the first report time to arrive. Under **Current readings**, check that **Wi-Fi** says **Connected** and **Last contact** advances. Reload the page and confirm that the same Mini is still online.

Before you publish a control, the revisions may say **Not configured** and **Last sync** may say **Not confirmed**. That is expected. Open **Configure** and check that your lamp is listed in the right room. Continue to [Chapter 6](06-controls.md) for your first publication.

![Wi-Fi and revision fields before the first publication](images/qa-first.jpg)

**Image source** · Five Mini screens come from the build 1002 simulator. Three phone views use its original portal with simulated Wi-Fi networks and responses. The four Manager screenshots are from QA. The device name on your own Mini will differ from the simulator example. Scan only the QR on your own device. The setup, password warning and adoption labels were checked on a physical Mini.

[Previous](04-dashboard.md) · [Contents](README.md) · [Next](06-controls.md)

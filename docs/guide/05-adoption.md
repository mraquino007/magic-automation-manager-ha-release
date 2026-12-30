# 5. Setting Up Your First Magic Box

Build 1002 uses English. Earlier screenshots show 803. Follow the labels for your installed build and skip Wi-Fi setup if you already see **Awaiting adoption**.

## 5.1 Powering On Your Magic Box

Connect the Mini to USB power. Look for the welcome screen. If the screen is dark, tap once to wake it. The first touch only wakes the display. Tap **Continue** or **Continuar** to begin.

![Welcome screen](images/welcome.png) ![Waiting for adoption after joining Wi-Fi](images/connected.png)

If the Mini already shows **Adotada** (Adopted), identify its current Manager before proceeding. A reset would erase its connection.

## 5.2 Scanning the QR Code

Open the camera on your phone and scan the QR code shown on the Mini. Accept the prompt to join its temporary Wi-Fi network. Stay connected if the phone warns that this network has no internet access.

The QR contains temporary network credentials. Keep it private. The setup session continues when the display sleeps. To abandon the session, wake the Mini and tap **Voltar** (Back). Use the new QR on your next attempt.

## 5.3 Connecting to Wi-Fi
1. The setup page should open on your phone. If it does not, stay connected to the Mini's temporary network and open [the local setup page](http://172.16.0.1/) in a browser.
2. Pick your site's 2.4 GHz Wi-Fi network. Enter its password on the phone and submit it. If rejected, select the network again and carefully re-enter the password.
3. Wait for **Wi-Fi conectado** (Wi-Fi connected) and **Awaiting adoption** or **Aguardando adoção**. The temporary network closes. Reconnect your phone to your usual Wi-Fi.



## 5.4 Discovering Magic Boxes

Open **Magic Home → Magic Boxes → Discovered Magic Boxes**. If the list stays empty, check the Mini and Home Assistant addresses in the router. [Check the subnet](09-troubleshooting.md#93-discovery-and-adoption-issues) before resetting anything. If the list stays empty, check the Mini and Home Assistant addresses in the router. [Check the subnet](09-troubleshooting.md#93-discovery-and-adoption-issues) before resetting anything. Compare the displayed name with the name on the Mini. The last characters help distinguish similar units. If two names look alike, connect one new Mini at a time.

![Available Mini with the Adopt button](images/adopt.png)

## 5.5 Adopting a Magic Box

Choose **Adopt** on the matching **Available** row once. Adoption establishes the link that allows this Manager to communicate with this Mini. Wait for **Adopted · Online** in the dashboard and **Adopted** or **Adotada** on the Mini.

If the row says **Found**, **Conflict** or **Reported as managed elsewhere**, stop and check the identity and compatibility in [Chapter 9](09-troubleshooting.md#93-discovery-and-adoption-issues).

## 5.6 Naming Your Magic Box

Expand the newly adopted device. Choose **Rename**, enter a recognizable name such as **Guest Mini**, then confirm. Use a name that identifies the physical controller even if someone carries it into another room.

## 5.7 Verifying Device Connectivity

Expand the Mini and wait for **Current readings**. The first reading may take a few seconds. Check that **Last contact** advances and **Wi-Fi** shows **Connected**. Reload the page and confirm that the same Mini still shows **Adopted · Online**.

Before the first publication, both revisions can show **Not configured** and **Last sync** can show **Not confirmed**. These values alone do not indicate a failed adoption. Open **Configure** to review the available rooms. If every room has zero eligible controls, close the editor and check the assignments in Home Assistant before publishing.

> **Ready to publish** — You can identify the Mini by name, it is online and its readings are current. An adopted Mini can still have an empty selection.

[Previous](04-dashboard.md) · [Contents](README.md) · [Next](06-controls.md)

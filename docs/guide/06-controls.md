# 6. Configuring and Using Your Magic Box

## 6.1 Selecting Your Magic Box

Open **Magic Home → Magic Boxes**. Expand **Guest Mini** and select **Configure**. Confirm that the name above the controls matches the device in your hand.

## 6.2 Selecting Areas and Entities

Expand **Guest room**. Check the box beside the lamp you identified in HA. If available, select the air conditioner too. Read the smaller entity ID under each name. Two controls with similar names may operate different outputs.

![Guest Mini with two selected controls](images/publish.png)

For a first test, a single device is enough. You can add other areas later. **Include room for beacon navigation** is for a mapped room with no controls. Skip that option for now.

## 6.3 Organizing Controls

Use the up and down arrows to put the most frequently used control first. The example opens on the air conditioner and then moves to the lamp. Check the room and control totals above the list.

> **Review the entire selection.** Publishing replaces this Mini's previous permissions and order. Unchecking every control removes all control access. Selecting a switch authorizes that specific output.



## 6.4 Publishing Your Configuration
1. Review any removals. If something is missing unexpectedly, restore the entity in HA before refreshing. A refresh may discard unsaved choices.
2. Choose **Publish** once. Keep the Mini powered and connected while it loads the configuration and restarts.
3. Wait for **Published and synchronized** and a revision number. Reopen the card and compare **Applied revision** with **Manager revision**. Both should show the new number.

This sends controls to one Mini. Its firmware stays in place. If you see only **Apply** or the revisions disagree, follow [section 9.5](09-troubleshooting.md#95-configuration-and-publishing-issues).

## 6.5 Understanding the Magic Box Interface

Read the room name at the top before using a control. The line below it identifies the control or its state. The center shows the main value and the large button gives the next action. Build 1002 uses **ON** and **OFF**. On 803, **Ligar** means turn on. **Desligar** means turn off.

![Manual room selection](images/manual.png) ![Automatic room selection](images/automatic.png)

## 6.6 Navigating Between Rooms

Wake the display. From the main control screen, swipe left or right to choose a room manually. **AUTO** disappears. If you only published one room, there is nowhere else to swipe.

To try a second room, add it in Configure, keep the first room selected and publish again. Practice changing rooms without pressing any power buttons. Automatic selection comes later in Chapter 7.



## 6.7 Switching Controls with KEY3

On the main screen, press the physical **KEY3** button once or tap the control name below the room. The room stays the same. Each press advances one control. After the last, you return to the first. Holding the key advances only once.

With two controls, the active dot moves between two positions. With three or more, the first and last dots mark the endpoints. All intermediate controls share the middle dot. Check the name when moving between them.

## 6.8 Operating Your Devices

**Lighting.** Select the lamp, check its actual state, then tap the power button once. Wait for the light and the screen to agree before doing anything else.

**Climate.** Select the air conditioner. Turn on cooling and look for **Resfriando** (Cooling). Use **+** or **−** for the target temperature. Swipe up for fan speed if available. One, two or three lit blades indicate low, medium or high. **AUTO** here means automatic fan speed.

![Fan speed choices](images/options.png) ![Timer ready to start](images/timers.png)

**Timer.** Swipe up again, or once from temperature if there is no fan page. When available, Timer opens at **01:00**. Use 30-minute steps from **00:30** to **12:00**. **Iniciar** starts the countdown. **Cancelar** stops the countdown and leaves the appliance running. Swipe down one page at a time to return.

## 6.9 Verifying Device Responses

With permission, change one output, check the physical device and compare its state with HA and the Mini. Restore the original state. Infrared equipment can miss a command even when HA updates. If the actual result differs, stop and check [section 9.7](09-troubleshooting.md#97-unresponsive-controls).

[Previous](05-adoption.md) · [Contents](README.md) · [Next](07-location.md)

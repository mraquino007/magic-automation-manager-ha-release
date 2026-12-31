# 6. Publish your first controls

**Mini 1.0.0 · build 1501** · Illustrations from earlier English builds show sample devices. Follow the version numbers in this guide.

## 6.1 Start with a lamp

Open **Magic Home → Magic Boxes**, expand the Mini you just adopted and choose **Configure**. Open the room where Home Assistant lists your lamp. Room names stay in the language you used in Home Assistant.

Select the lamp and read its entity ID. In this example, **Test light** is `light.mam_test_light`. A lamp alone is enough. We also selected a compatible virtual air conditioner in QA.

![The selected Test AC and Test light with their Home Assistant entity IDs and ordering arrows](images/qa-ready.jpg)

**Unavailable or incompatible** means you cannot select that control right now. Check its availability in Home Assistant. An air conditioner can work in Home Assistant and still need compatibility checks in the Manager. The virtual Test AC shown here used a QA-only temperature and timer configuration.

## 6.2 Review the selection

Use the arrows to put your preferred control first. Review all rooms. Publishing replaces this Mini’s entire selection and order. If an existing control is missing unexpectedly, stop and check the entity before publishing.

![Publish, Refresh and Close below the control editor](images/qa-publish.jpg)

## 6.3 Publish and verify

Choose **Publish** once. Leave the Mini powered and on Wi-Fi while it restarts. Wait for **Published and synchronized** and note the revision.

![Manager confirms the synchronized revision](images/qa-result.jpg)

The confirmation can appear before the readings update. Allow a few seconds. Compare **Applied revision** and **Manager revision** in **Current readings**. Both should match the number you just saw. If they differ, wait for reconnection and refresh the readings before trying again.

![Matching applied and Manager revisions on the physical Mini](images/qa-applied.jpg)

## 6.4 Try the light

Tap once to wake the screen. With more than one published room, swipe sideways to choose the room manually. Check the room name before acting. If the air conditioner appears first, press **KEY3** to reach the lamp. Confirm the name before tapping **ON** or **OFF**. Check that the lamp and its Home Assistant state agree, then restore its original state. A virtual light changes only in software.

![The bulb is off and ON is the next action](images/lamp-off.png) ![The bulb is lit and OFF is the next action](images/lamp-on.png)

The word on the power button tells you what the next tap will do. Look at the bulb above it to see the current state.

## 6.5 Change rooms and controls

Swipe left or right from the main control screen to select a room. A manual choice hides **AUTO**. With just one room, stay on that screen. Swipe down on the main screen to resume automatic room selection after setting up beacons.

![Manual selection in the guest room](images/manual.png) ![Automatic selection in the primary bedroom](images/automatic.png)

Press **KEY3** once or tap the control name below the room to advance. A long press advances once. The last control wraps to the first. With two controls, the filled dot moves between two positions. With three or more, the end dots mark the first and last. All intermediate controls share the center dot. Read the control name before sending a command.

## 6.6 Adjust cooling and fan speed

If your AC supports cooling, select it and tap **ON**. A snowflake indicates cooling. Adjust the target using **+** or **−**. Wait for the new setting to appear in HA. With an infrared unit, confirm the appliance responded too. Tap **OFF** to stop cooling.

![Cooling with the target temperature](images/temperature.png) ![Fan speed choices and automatic fan mode](images/timers.png)

While cooling, swipe up for fan speed if available. One, two and three lit blades indicate low, medium and high. **AUTO** on this page controls fan speed. **AUTO** in the top bar refers to the room. Swipe down to return one page.

## 6.7 Schedule a shutdown

Swipe up from the fan page, or directly from temperature if there is no fan page. A new adoption does not create a Timer link. The public editor cannot assign one. If an existing assignment carries over, verify the timer and the Home Assistant shutdown automation before relying on timed shutoff. Timer appears only when the selected AC has a working timer association. Confirm that its shutdown automation targets the correct unit.

![Timer set to one hour before starting](images/draft.png)

Start at **01:00** or use 30-minute steps from **00:30** to **12:00**. Tap **Start** and check that the seconds decrease. **Cancel** stops the countdown without turning off the AC. The timer runs in HA. The shutdown can still happen when the Mini is offline if HA and the automation stay available.

**Try a round trip.** Return to the main screen, change rooms and come back. The same timer should show the time remaining. For a mismatch, see [section 9.8](09-troubleshooting.md#98-synchronization-issues).

**Image source** · The Manager examples show a physical Mini with a QA-only virtual AC. The toolbar comes from the earlier QA profile. Mini illustrations use Sprint 010 simulator data.

## Adjusting brightness

For a dimmable light, tap ON to use the current schedule or drag across the power button and release to set brightness directly. Move outside the button before releasing to cancel. Wait for confirmation. To edit time windows, open **Magic Home → Areas**, expand the room and light, then choose **Brightness Schedule → Add Schedule**. Set the start, end and percentage and save. A new time window applies at the next ON.

[Previous](05-adoption.md) · [Contents](README.md) · [Next](07-location.md)

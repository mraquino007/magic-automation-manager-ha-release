# 7. Configuring Indoor Location

## 7.1 Understanding Indoor Location

This chapter is optional. The Mini listens for Bluetooth signals from iBeacons and compares them with the room assignments you published. Automatic selection changes the room shown on screen. Walking into a room does not turn anything on.

## 7.2 Understanding UUID, Major and Minor

A beacon broadcasts three values. The **UUID** identifies your installation. **Major** can group rooms, for example by floor. **Minor** can distinguish rooms in that group. Together they must identify one room unambiguously.
- **Guest room** — installation UUID, Major **1**, Minor **1**.
- **Study** — same installation UUID, Major **1**, Minor **2**.

Major and Minor each accept whole numbers from 0 through 65535. Record which beacon belongs in which room before mounting them.

## 7.3 Choosing Your Installation UUID

Open **Magic Boxes → Installation UUID**. Keep the suggested UUID or choose **Edit** to enter the one your beacons already use. Verify the full value before saving. Changing an existing installation requires checking every beacon assignment.

Use **Copy with hyphens** or **Copy without hyphens** to match the beacon's setup app. Both forms represent the same 32 hexadecimal digits.

## 7.4 Configuring Your iBeacons

In the manufacturer's app, connect to the first beacon. Choose iBeacon mode, paste the UUID and enter the room's Major and Minor. Save and enable broadcasting. Repeat for the second beacon with its own Minor.

### BP104D example (version 5.5.2)

For the [two-room tutorial](https://magichomeautomation.github.io/tutorial.html#beacons), use **Copy without hyphens** in MAM. Connect to one beacon at a time and label it with its room. Scroll to **Beacon Slot**. On both test units the first iBeacon slot was disabled. Find the intended active entry or choose **Add + → iBeacon**. Paste your own installation UUID, enter Major and Minor, switch **Enabled** on inside that entry and tap **Save**.

| BP104D setting | Guest room | Study |
| --- | --- | --- |
| Active iBeacon slot | 3 | 4 |
| UUID | Your MAM UUID | Same UUID |
| Major | 1 | 1 |
| Minor | 1 | 2 |
| Enabled | On | On |
| Interval | 200 ms | 200 ms |
| TxPower | −10 | −19.5 |
| RSSI at 1 m | −59 | −59 |

The slot number indicates a position in the beacon app. Use Minor **1** and **2** in MAM even though the two active slots in the example are **3** and **4**. Leave unrelated slots alone. The power values in the table reflect one home. Keep the calibrated **RSSI at 1 m** setting and adjust **TxPower** one step at a time during the walk.

> **Verify the broadcast.** Use the manufacturer's scanner to read what each beacon actually transmits. Saving a value in Magic Home cannot program a physical beacon.



## 7.5 Assigning iBeacons to Areas
1. Open **Magic Home → Areas** and expand **Guest room**.
2. Choose **Add beacon** or **Replace**. Compare the UUID, enter Major **1** and Minor **1** for the example, then save.
3. Repeat for **Study** with Minor **2**. Reopen both areas and compare the saved values with your notes.
4. Under **Magic Boxes → Configure**, keep the desired controls selected. For a mapped room without controls, choose **Include room for beacon navigation**. Publish to each Mini that should follow the mapping. Even if the controls are unchanged, publish again after changing beacon assignments. Wait for the new Applied and Manager revisions to match before walking.

## 7.6 Positioning and Adjusting Signal Strength

Start inside each room, away from shared doorways and large metal surfaces. Walk the normal route in both directions. If a beacon dominates the neighboring room, move it farther inside its own room or reduce its power one step. Change one thing at a time and repeat the same walk.

The Mini waits for a convincing change in signal before switching. Near a doorway the previous room can stay visible. A missing room may also indicate a wrong UUID. Check the transmitted values before increasing power.

## 7.7 Verifying Beacon Assignments

From the main screen, swipe down to return to **AUTO**. Pause in each room and compare its displayed name with the room you are standing in. Walk back. Check both directions without operating appliances.

![A mapped room with no controls](images/empty.png)

**Finding room...** means the Mini is still locating a room. **Não existem controles cadastrados** means the room was found but has no controls. Swipe sideways for manual selection whenever you are unsure.

[Previous](06-controls.md) · [Contents](README.md) · [Next](08-management.md)

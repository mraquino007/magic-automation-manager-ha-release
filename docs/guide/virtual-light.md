# Try the Mini without a physical lamp

Already have a working light? Assign it to a room in Home Assistant and [continue with the Mini](https://magichomeautomation.github.io/guide.html). Skip the YAML below.

This optional example creates a virtual lamp backed by a helper. We tested it on Home Assistant Core 2026.12.3 with Manager v0.0.6 and a physical Mini running build 803. It operates no electrical output.

## Create the light on a test installation

1. Make a backup. Use your Home Assistant file editor to open `/config/configuration.yaml`. This example assumes the two IDs below are unused.
2. On a fresh installation, append the following at the left margin. If `input_boolean:` or `template:` already exists, merge only the child entries into the appropriate section or included file. Never duplicate a top-level key.

```yaml
input_boolean:
  mam_test_light_state:
    name: MAM test light state
    initial: false

template:
  - light:
      - name: "Test light"
        unique_id: mam_test_light_109
        default_entity_id: light.mam_test_light
        state: "{{ is_state('input_boolean.mam_test_light_state', 'on') }}"
        turn_on:
          - action: input_boolean.turn_on
            target:
              entity_id: input_boolean.mam_test_light_state
        turn_off:
          - action: input_boolean.turn_off
            target:
              entity_id: input_boolean.mam_test_light_state
```

3. Save. Run **Developer tools → YAML → Check configuration**. If validation fails, undo the edit and check again. Restart Home Assistant only after a successful check and when safe to interrupt it.
4. Open **Settings → Devices & services → Entities**. Find `light.mam_test_light`, open its settings, assign an **Area** and save. Toggle it on and off in Home Assistant. It starts off after a restart.

## Publish and verify

In **Magic Home → Areas → View lighting by area**, find **Test light**. [Connect and adopt the Mini](https://magichomeautomation.github.io/guide.html#connect), then publish **Test light** from its room. Leave the helper alone.

With the light off, tap **ON** (803 shows **Ligar**) on the Mini. Check that Home Assistant shows **On** and the Mini offers **OFF** (803 shows **Desligar**). Tap it and confirm **Off** in History. This is the same off → on → off sequence recorded in our test.

To remove the example, deselect only this light, preserve the other selections and publish again. After synchronization, remove just the YAML entries you added, validate and restart when safe.

# Pi 400 field check

Use a bench setup first. Complete this on the actual two displays; host tests are not evidence of touch routing or radio operation on the Pi.

## Before connecting hardware

- [ ] Record `uname -m`, `python3 -V`, `echo "$XDG_SESSION_TYPE"` and `echo "$DISPLAY"`. Expect aarch64, Python 3.11+ and a graphical session with X11 or XWayland.
- [ ] Run `sh setup_pi.sh`, then `sh run.sh --list-displays`. Check for two distinct display rectangles.
- [ ] Run `sh run.sh --smoke --windowed`. Check that both roles report SIM, recording and a successful exit. No real serial device is required.
- [ ] Disconnect the network, then run `sh run.sh --demo --vis`. Confirm one live display and one operator display. If reversed, set both `monitor` indices in `config.toml`; use `--windowed` and F11 where the compositor requires manual placement. The optional model is movable.
- [ ] Touch all four corners on both screens. Ensure the correct screen receives the input. Verify light/dark and high-contrast modes in field lighting.
- [ ] On SIM, enter a GPS target via the keypad. Check the track, first fix, target radius, follow, pan and zoom. Try the intended tile directory or ZIP, then a missing directory. A coordinate grid must remain usable offline.
- [ ] While samples arrive, inspect a chart, expand battery and check voltage/current units, move the cursor and return to Follow. Confirm the header and recording keep advancing. Tap the horizon and orbit the model.
- [ ] Hold one log, check the connection twice, then resume. Restart just the live view. The packet counter, history, target and recording should survive. Close the model independently.
- [ ] Retrieve the simulated log and stop telemetry. Reopen the recorded CSV using `sh run.sh --replay path/to/telemetry_data.csv`. Check counts, phase changes, trajectory and timestamps, and repeat with the static browser site.
- [ ] Confirm reset creates a new recording, not an overwrite. Repeat with a deliberately unavailable test output path. File errors must be visible on both screens.

## Bench integration

- [ ] Confirm configured team, baud, device permissions, GPS units, pressure data and the receiver's camera/mechanism ID convention using a test endpoint. Confirm local TX records separately from replies.
- [ ] With a simulated peer, check the intended joystick directions and button mapping. Forwarding should be off initially and should stop on unplug, even with another device present. Verify no pending review or queued action crosses a reconnect.
- [ ] Compare the expected, received, rejected and saved counts on a representative bench session. Check cold startup and removal/reconnection of a serial adapter.
- [ ] Keep the old station available until the team accepts the new one. Preserve all recordings if reverting.

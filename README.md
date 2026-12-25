# ![pod — pause-on-dictate for Linux](assets/cover.png)

Pauses your music while you talk. Resumes it after.

Needs Linux with systemd and PipeWire or PulseAudio.

## Install

Linux only.

```bash
curl -fsSL https://raw.githubusercontent.com/easelabs-in/pause-on-dictate/main/install.sh | bash
```

It may ask for your password. If it says so, log out and in once.

Using an AI agent? Tell it:

```
Install pod by following https://github.com/easelabs-in/pause-on-dictate/blob/main/INSTALL.md
```

## Use

Press your dictation shortcut (`Ctrl+Shift+X`). Music stops. Press again, it resumes.

Apps that can't pause, like Discord, are muted instead.
On a call? Run `pod set MUTE_MIC all` so the call can't hear you dictate.

## Top-bar icon (optional)

```bash
pod icon on
```

Turn pod off, pick apps to mute, or mute your mic while dictating.
With the browser extension, also choose if Meet pauses or stops music.
GNOME needs the [AppIndicator extension](https://extensions.gnome.org/extension/615/appindicator-support/).

## Browser extension (optional)

For Google Meet, and for resuming more than one tab.

```bash
pod setup
```

Works with Chrome, Chromium, Brave, Edge, Vivaldi and Helium.

Click the extension icon to choose. Pause and stop are in the top-bar icon too:

| Option | What happens |
|---|---|
| Pause music | Unmute pauses. Mute resumes. |
| Stop music | Unmute stops. It stays off. |
| Also when others speak | Same, when anyone in the call talks. |

## Settings

File: `~/.config/pause-on-dictate.conf` ([example](pause-on-dictate.conf.example)).
Then run `systemctl --user restart pause-on-dictate`.

| Setting | Default | Meaning |
|---|---|---|
| `TOGGLE_KEY` | `ctrl+shift+x` | Dictation shortcut |
| `CANCEL_KEY` | `esc` | Cancel key, or `none` |
| `FADE_MS` | `400` | Fade time, `0` for none |
| `ENABLED` | `yes` | `no` turns pod off |
| `MUTE_APPS` | `all` | Apps to mute: `all` (not browsers), `none`, or names like `"discord zoom"` |
| `MUTE_MIC` | `none` | Apps that lose your mic while you dictate: `none`, `all`, or names |
| `MEET_MODE` | `pause` | Unmuting in Meet: `pause` or `stop` music |
| `DETECT` | `keys` | `keys`, `mic`, `hex` or `none` |

[Hex](https://anoma.ly/hex) shortcuts are picked up automatically.

## Scripts

```bash
pod signal call on     # pause
pod signal call off    # resume
pod signal call stop   # stop for good
```

## Help

```bash
pod doctor                    # find problems
journalctl --user -u pause-on-dictate -f   # logs
pod uninstall                              # remove
```

MIT License

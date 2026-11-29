# Setup for Mac

1. Install [Python 3.13](https://www.python.org/downloads/macos/), then run `Install Certificates.command` from the **Python 3.13** folder in Applications.
2. Open Terminal in the folder where you want to keep the app. Use your home folder (`cd ~`) if you plan to enable automatic startup. To open another folder, type `cd` followed by a space, drag the folder from Finder into Terminal and press **Enter**.
3. Clone the repository and create the virtual environment.

    ```sh
    git clone https://github.com/mihail-pop/media-journal.git
    cd media-journal
    python3.13 -m venv venv
    ```

    If macOS offers to install the Command Line Developer Tools when you run `git`, install them and try again.

4. Install the dependencies, set up the database and collect static files.

    ```sh
    venv/bin/python -m pip install -r requirements.txt
    venv/bin/python manage.py migrate
    venv/bin/python manage.py collectstatic --noinput
    ```

5. Start Media Journal. Replace `Europe/London` with your timezone.

    ```sh
    TZ=Europe/London venv/bin/python -m waitress --listen=0.0.0.0:8090 --threads=8 media_journal.wsgi:application
    ```

6. Open [http://localhost:8090](http://localhost:8090) and add your keys in **Settings → API Keys**. Press `Ctrl+C` in Terminal to stop the app before enabling either startup option below.

## Access from Other Devices

Hold **Option** and click the Wi-Fi icon to find your Mac's IP address. On a device on the same network, open an address like `http://192.168.1.15:8090`.

## Start at Sign-in

Run `mkdir -p ~/Library/LaunchAgents`, then save the following as a plain-text file at `~/Library/LaunchAgents/com.mediajournal.plist`. Replace both project paths and the timezone.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.mediajournal</string>
    <key>WorkingDirectory</key>
    <string>/PATH/TO/YOUR/media-journal</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>TZ</key>
        <string>Europe/London</string>
    </dict>
    <key>ProgramArguments</key>
    <array>
        <string>/PATH/TO/YOUR/media-journal/venv/bin/python</string>
        <string>-m</string>
        <string>waitress</string>
        <string>--listen=0.0.0.0:8090</string>
        <string>--threads=8</string>
        <string>media_journal.wsgi:application</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
</dict>
</plist>
```

Load the agent in Terminal.

```sh
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.mediajournal.plist
```

To stop it for the current session, replace `bootstrap` with `bootout`.

## Start Before Sign-in

Use a LaunchDaemon instead of the sign-in agent. Save a copy of the plist above as `com.mediajournal.plist` in the project folder and add these lines inside its main `<dict>`. Use the short username of the Mac account that owns the project.

```xml
<key>UserName</key>
<string>YOUR_MAC_USERNAME</string>
```

From the project folder, install and start the daemon.

```sh
sudo install -o root -g wheel -m 600 com.mediajournal.plist /Library/LaunchDaemons/com.mediajournal.plist
sudo launchctl bootstrap system /Library/LaunchDaemons/com.mediajournal.plist
```

To stop it, run `sudo launchctl bootout system /Library/LaunchDaemons/com.mediajournal.plist`.

## Updating

Make a backup in **Settings → Backup**, then stop the app. From the project folder, run the update commands and start the app again.

```sh
git pull
venv/bin/python -m pip install -r requirements.txt
venv/bin/python manage.py migrate
venv/bin/python manage.py collectstatic --noinput
```

<div markdown="1" style="display: flex; justify-content: center; gap: 15px; flex-wrap: wrap;">

[Read the Remote Access Guide](../configuration/remote-access.md){ .md-button }
[Read the Authentication Guide](../configuration/authentication.md){ .md-button }

</div>

# Setup for Linux (Ubuntu/Debian)

1. Install Python 3.13 and Git.

    ```sh
    sudo apt update
    sudo apt install python3.13 python3.13-venv git
    ```

    If APT reports that the Python packages are unavailable, install Git with `sudo apt install git` and run `uv python install 3.13` after [installing uv](https://docs.astral.sh/uv/getting-started/installation/).

2. Open a terminal in the folder where you want to keep the app.

    ```sh
    git clone https://github.com/mihail-pop/media-journal.git
    cd media-journal
    python3.13 -m venv venv
    ```

3. Install the dependencies, set up the database and collect static files.

    ```sh
    venv/bin/python -m pip install -r requirements.txt
    venv/bin/python manage.py migrate
    venv/bin/python manage.py collectstatic --noinput
    ```

4. Start Media Journal. Replace `Europe/London` with your timezone.

    ```sh
    TZ=Europe/London venv/bin/python -m waitress --listen=0.0.0.0:8090 --threads=8 media_journal.wsgi:application
    ```

5. Open [http://localhost:8090](http://localhost:8090) and add your keys in **Settings → API Keys**. To stop the app, press `Ctrl+C` in the terminal.

## Access from Other Devices

Run `hostname -I` to find the host's IP address. On a device on the same network, open an address like `http://192.168.1.15:8090`.

## Start at Boot

Open the service file with `sudo nano /etc/systemd/system/mediajournal.service`. Paste the configuration below and replace the username, project paths and timezone.

```ini
[Unit]
Description=Media Journal
After=network.target

[Service]
User=YOUR_LINUX_USERNAME
WorkingDirectory=/PATH/TO/YOUR/media-journal
Environment="TZ=Europe/London"
ExecStart="/PATH/TO/YOUR/media-journal/venv/bin/python" -m waitress --listen=0.0.0.0:8090 --threads=8 media_journal.wsgi:application
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

In nano, press `Ctrl+O`, then `Enter` to save and `Ctrl+X` to exit. Stop any copy running in your terminal before starting the service.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now mediajournal
```

## Updating

Make a backup in **Settings → Backup**, then stop the app. If it runs as a service, use `sudo systemctl stop mediajournal`. From the project folder, run the update commands.

```sh
git pull
venv/bin/python -m pip install -r requirements.txt
venv/bin/python manage.py migrate
venv/bin/python manage.py collectstatic --noinput
```

Start the app again. For the service, use `sudo systemctl start mediajournal`.

<div markdown="1" style="display: flex; justify-content: center; gap: 15px; flex-wrap: wrap;">

[Read the Remote Access Guide](../configuration/remote-access.md){ .md-button }
[Read the Authentication Guide](../configuration/authentication.md){ .md-button }

</div>

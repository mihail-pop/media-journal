## Authentication

Media Journal opens without a login by default.

If you expose Media Journal to the internet through a reverse proxy or Cloudflare Tunnel, you should enable authentication. A login will then be required to access the app, including uploaded images and screenshots.

---

### Step 1: Create an Account

Create an administrator account (superuser) before enabling login. Choose a username and password. The email address is optional.

=== "Docker"

    From the folder containing `docker-compose.yml`, run this while the app is running.

    ```sh
    docker compose exec media-journal python manage.py createsuperuser
    ```

=== "Windows"

    **Windows installer**

    Open PowerShell in your installation folder, usually `%USERPROFILE%\MediaJournal`.

    ```powershell
    $journalRoot = (Get-Location).Path
    $journalState = Get-Content .\install-state.json -Raw | ConvertFrom-Json
    $journalRelease = Join-Path $journalRoot ("releases\" + $journalState.active_release)
    $env:DJANGO_SETTINGS_MODULE = "installed_settings"
    $env:MEDIA_JOURNAL_INSTALL_ROOT = $journalRoot
    $env:PYTHONPATH = "$journalRoot\support;$journalRelease\application"
    & "$journalRelease\env\Scripts\python.exe" "$journalRelease\application\manage.py" createsuperuser
    ```

    Close this PowerShell window when you finish.

    **Manual setup**

    Run this in PowerShell from the project folder.

    ```powershell
    .\venv\Scripts\python.exe manage.py createsuperuser
    ```

=== "Mac"

    Run this from the project folder.

    ```sh
    venv/bin/python manage.py createsuperuser
    ```

=== "Linux"

    Run this from the project folder.

    ```sh
    venv/bin/python manage.py createsuperuser
    ```

---

### Step 2: Enable the Login Screen

=== "Docker"

    In `docker-compose.yml`, uncomment `REQUIRE_LOGIN=True` under `environment`.

    ```yaml
    environment:
      - REQUIRE_LOGIN=True
    ```

    Apply the change.

    ```sh
    docker compose up -d
    ```

=== "Windows"

    **Windows installer**

    In your installation folder, set `require_login` to `true` in `config.json`. Select **Stop Media Journal** in the Start menu, then open **Media Journal** again.

    **Manual setup**

    Set this in PowerShell, then start the app from the same window.

    ```powershell
    $env:REQUIRE_LOGIN = "True"
    ```

    For Command Prompt or `run_journal.bat`, put this before the command that starts the app.

    ```bat
    set "REQUIRE_LOGIN=True"
    ```

=== "Mac"

    **Automatic startup**

    Add this to the existing `EnvironmentVariables` dictionary in `com.mediajournal.plist`.

    ```xml
    <key>REQUIRE_LOGIN</key>
    <string>True</string>
    ```

    Reload the LaunchAgent using the [sign-in commands](../setup/mac.md#start-at-sign-in). For a LaunchDaemon, edit the project copy of the plist and use the [boot commands](../setup/mac.md#start-before-sign-in) to stop and reinstall it.

    **Manual setup**

    Set this in Terminal, then start the app from the same window.

    ```sh
    export REQUIRE_LOGIN=True
    ```

=== "Linux"

    **Automatic startup**

    Add this under `[Service]` in `/etc/systemd/system/mediajournal.service`.

    ```ini
    Environment="REQUIRE_LOGIN=True"
    ```

    Reload the configuration and restart the service.

    ```sh
    sudo systemctl daemon-reload
    sudo systemctl restart mediajournal
    ```

    **Manual setup**

    Set this in your terminal, then start the app from the same window.

    ```sh
    export REQUIRE_LOGIN=True
    ```

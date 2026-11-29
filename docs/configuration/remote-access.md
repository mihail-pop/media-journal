## Remote Access

Use Tailscale for private access or a Cloudflare Tunnel to reach Media Journal through a public URL.

---

### Option 1: Tailscale

Install [Tailscale](https://tailscale.com/) on the machine running Media Journal and on each device you want to use. It connects your devices through an encrypted network and is free for personal use. You can use it without buying a domain or exposing the app to the internet.

If you use Private DNS on Android (such as AdGuard DNS) and the Tailscale address fails to resolve, try turning off Private DNS.

#### HTTPS with Tailscale Serve

Use [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) for a private HTTPS address. This lets you install Media Journal on your phone’s home screen.

1. Start Media Journal and open a terminal on the machine running it.
2. Run the command below. Replace `8090` with your app’s port if it differs. If Tailscale asks you to enable HTTPS, follow the link it provides.

    ```sh
    tailscale serve --bg http://127.0.0.1:8090
    ```

3. Copy the HTTPS address printed by Tailscale, such as `https://your-device.your-tailnet.ts.net`. Add it to `CSRF_TRUSTED_ORIGINS` using the steps below, then restart Media Journal.
4. Open the address on your phone while connected to Tailscale. You can then [add Media Journal to your home screen](../app-guide/how-to-use.md#28-add-to-your-home-screen).

The `--bg` option keeps Serve configured across reboots. To turn it off, run this command.

```sh
tailscale serve --https=443 off
```

---

### Option 2: Cloudflare Tunnel

A Cloudflare Tunnel connects Media Journal to a public URL that you can open in a browser. You’ll need a domain set up in Cloudflare and `cloudflared` on the machine running the app. [Cloudflare Tunnel setup guide](https://developers.cloudflare.com/tunnel/get-started/)

Registrars such as [Porkbun](https://porkbun.com/products/domains) sometimes offer domains for around $1–$2 for the first year. Check whether a free subdomain service works with Cloudflare before using it.

Before making the app public, enable [authentication](authentication.md) and configure your HTTPS address below.

---

### Configuring the App for a Domain

An HTTPS proxy can cause CSRF errors when you sign in or save changes. Set `CSRF_TRUSTED_ORIGINS` to the address you open in your browser. Include `https://` and any non-default port, and omit the trailing slash and page path. Separate multiple origins with commas.

For a public Docker or manual install, also set `SECRET_KEY` alongside `CSRF_TRUSTED_ORIGINS` to a long random value. The Windows installer generates its own key. [Django’s secret key guidance](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/#secret-key)

=== "Docker"

    In `docker-compose.yml`, uncomment `CSRF_TRUSTED_ORIGINS` under `environment` and enter your HTTPS origin.

    ```yaml
    environment:
      - CSRF_TRUSTED_ORIGINS=https://your-domain.com
    ```

    Apply the change.

    ```sh
    docker compose up -d
    ```

=== "Windows"

    **Windows installer**

    In your installation folder, set `csrf_trusted_origins` in `config.json` to your HTTPS origin. Select **Stop Media Journal** in the Start menu, then open **Media Journal** again.

    **Manual setup**

    Set this in PowerShell, then start the app from the same window.

    ```powershell
    $env:CSRF_TRUSTED_ORIGINS = "https://your-domain.com"
    ```

    For Command Prompt or `run_journal.bat`, put this before the command that starts the app.

    ```bat
    set "CSRF_TRUSTED_ORIGINS=https://your-domain.com"
    ```

=== "Mac"

    **Automatic startup**

    Add this to the existing `EnvironmentVariables` dictionary in `com.mediajournal.plist`.

    ```xml
    <key>CSRF_TRUSTED_ORIGINS</key>
    <string>https://your-domain.com</string>
    ```

    Reload the LaunchAgent using the [sign-in commands](../setup/mac.md#start-at-sign-in). For a LaunchDaemon, edit the project copy of the plist and use the [boot commands](../setup/mac.md#start-before-sign-in) to stop and reinstall it.

    **Manual setup**

    Set this in Terminal, then start the app from the same window.

    ```sh
    export CSRF_TRUSTED_ORIGINS=https://your-domain.com
    ```

=== "Linux"

    **Automatic startup**

    Add this under `[Service]` in `/etc/systemd/system/mediajournal.service`.

    ```ini
    Environment="CSRF_TRUSTED_ORIGINS=https://your-domain.com"
    ```

    Reload the configuration and restart the service.

    ```sh
    sudo systemctl daemon-reload
    sudo systemctl restart mediajournal
    ```

    **Manual setup**

    Set this in your terminal, then start the app from the same window.

    ```sh
    export CSRF_TRUSTED_ORIGINS=https://your-domain.com
    ```

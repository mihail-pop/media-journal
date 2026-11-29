# Setup for Docker

1. Install [Git](https://git-scm.com/install) and [Docker with Compose](https://docs.docker.com/compose/install/), then start Docker.
2. Clone the repository and enter the project folder.

    ```sh
    git clone https://github.com/mihail-pop/media-journal.git
    cd media-journal
    ```

3. In `docker-compose.yml`, uncomment `TZ` and set it to your timezone, for example `TZ=Europe/London`. If left unset, the app uses UTC.
4. Start Media Journal.

    ```sh
    docker compose up -d
    ```

5. Open [http://localhost:8090](http://localhost:8090) and add your keys in **Settings → API Keys**.

Your database (`data/db.sqlite3`) and media files (`media/`) stay in the project folder when you replace the container.

If port `8090` is taken, change the first number in `8090:8000` in `docker-compose.yml` and use that port in your browser.

## Updating

Run this from the project folder.

```sh
docker compose up -d --pull always
```

## Remote Access

If you plan to use a tool like Cloudflare Tunnels to access the app remotely, you need to whitelist your domain name.

Open `docker-compose.yml`, uncomment `CSRF_TRUSTED_ORIGINS` and add your remote URL.

```yaml
environment:
  - CSRF_TRUSTED_ORIGINS=https://your-domain.com
```

If you have multiple domains, separate their URLs with commas.

---

## Authentication

If you expose the app to the internet, it is highly recommended to turn on authentication. You can enable it by uncommenting `REQUIRE_LOGIN=True` in `docker-compose.yml`.

To log in, you will also need to create an administrator account (superuser).

<div markdown="1" style="display: flex; justify-content: center; gap: 15px; flex-wrap: wrap;">

[Read the Authentication Guide](../configuration/authentication.md){ .md-button }

</div>

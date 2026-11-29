# Contributing

Bug fixes and small features are welcome! If you have a bigger change in mind, please open an issue first so we can talk it through before you put time into it.

## Branching Strategy

* **`main`** contains stable releases.
* **`development`** is where changes are tested before release. Open pull requests against this branch.

## Development Environment (DEBUG Mode)

Set `MJ_DEV=True` in the terminal that runs Django to enable debug pages and serve static files from the source folders. In VS Code, add the setting for your OS to `.vscode/settings.json`.

=== "Windows"

    ```json
    {
        "terminal.integrated.env.windows": {
            "MJ_DEV": "True"
        }
    }
    ```

=== "Mac"

    ```json
    {
        "terminal.integrated.env.osx": {
            "MJ_DEV": "True"
        }
    }
    ```

=== "Linux"

    ```json
    {
        "terminal.integrated.env.linux": {
            "MJ_DEV": "True"
        }
    }
    ```

Open a new terminal after saving. Run `manage.py runserver` using the Python from your virtual environment.

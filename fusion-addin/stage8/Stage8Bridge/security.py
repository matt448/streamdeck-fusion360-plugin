import os
import secrets


def auth_token_path():
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA")
        if not root:
            raise RuntimeError("LOCALAPPDATA is not set")
    elif os.name == "posix" and os.uname().sysname == "Darwin":
        root = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        root = os.environ.get(
            "XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config")
        )
    return os.path.join(root, "FusionDeck", "auth-token")


def load_or_create_auth_token(path=None):
    path = path or auth_token_path()
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        with open(path, "r", encoding="ascii") as token_file:
            token = token_file.read().strip()
        if len(token) < 32 or not token.isascii():
            raise RuntimeError("The Stage 8 authentication token file is invalid")
        return token

    token = secrets.token_urlsafe(32)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as token_file:
            token_file.write(token + "\n")
        if os.name != "nt":
            os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    return token

import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet

os.umask(0o077)
if not Path(".env").exists():
    port = int(os.getenv("COLLAB_DB_PORT", "55483"))
    if not 0 < port <= 65535:
        raise ValueError("Invalid COLLAB_DB_PORT")
    pw = secrets.token_hex(24)
    with Path(".env").open("x") as env:
        env.write(
            f"COLLAB_DB_PORT={port}\nCOLLAB_PASSWORD={pw}\nDATABASE_URL=postgresql+psycopg://collab:{pw}@127.0.0.1:{port}/collab\n"
        )


Path(".local").mkdir(exist_ok=True, mode=0o700)
if not Path(".local/profile.key").exists():
    with Path(".local/profile.key").open("xb") as f:
        f.write(Fernet.generate_key())

"""Bot status fixture. Only the isolated Compose project mounts this module."""

import os

from fastapi import FastAPI, Header, HTTPException

app = FastAPI()


@app.post("/internal/sway/status")
def status(data: dict, x_sway_key: str = Header("")):
    """Check the test service key and report the designated blocked account as inactive."""
    if x_sway_key != os.environ["SWAY_BOT_SECRET"]:
        raise HTTPException(403)
    return {"active": data["user_id"] in (101, 102)}

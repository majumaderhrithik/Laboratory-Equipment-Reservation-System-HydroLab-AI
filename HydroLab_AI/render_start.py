import os
from tempfile import TemporaryDirectory
from pathlib import Path

os.environ.pop("DEEPSEEK_API_KEY", None)
os.environ.pop("GLM_API_KEY", None)

from server import make_server
from db import Database
from services import Lab

with TemporaryDirectory(prefix="hydrolab-demo-") as folder:
    lab = Lab(Database(Path(folder) / "demo.db"))
    port = int(os.environ.get("PORT", "10000"))

    with make_server(lab, port, host="0.0.0.0") as server:
        print(f"HydroLab AI running on port {port}", flush=True)
        server.serve_forever()

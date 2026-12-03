"""Render the shared Compose topology for a Podman host with local PostgreSQL."""
import re
import sys
from pathlib import Path

import yaml


def main():
    registry, revision = sys.argv[1:]
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Expected a full Git commit SHA")
    root = Path(__file__).resolve().parents[2]
    services = yaml.safe_load((root / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    services["mcp-proxy"] = {
        "working_dir": "/app/02-backend",
        "command": ["python", "mcp_proxy.py"],
        "depends_on": [name for name in services if name.startswith("mcp-")],
        "restart": "unless-stopped",
    }
    for name, service in services.items():
        target = name if name in {"frontend", "inspecteur"} else "app"
        service["image"] = f"{registry}-{target}:{revision}"
        service["network_mode"] = "host"
        service.pop("build", None)
        service.pop("ports", None)
        if "env_file" in service:
            service["env_file"] = [
                "../../config/backend.env" if "02-backend" in path else "../../config/regisseur.env"
                for path in service["env_file"]
            ]
        if name == "frontend":
            service["command"] = ["npm", "start", "--", "--hostname", "127.0.0.1"]
        else:
            service["command"] = [
                "127.0.0.1" if arg == "0.0.0.0" else arg for arg in service["command"]
            ]
        env = dict(service.get("environment", {}))
        for key, value in env.items():
            if isinstance(value, str):
                env[key] = re.sub(r"^http://[a-z][a-z-]*:(\d+)", r"http://127.0.0.1:\1", value)
        if "FASTMCP_HOST" in env:
            env["FASTMCP_HOST"] = "127.0.0.1"
        if "A2A_TOKEN" in env:
            env["A2A_TOKEN"] = "${A2A_TOKEN:?Set A2A_TOKEN in compose.env}"
            for agent in ("INSPECTEUR", "COMPAGNON", "JUGE", "CONCIERGE"):
                env[f"{agent}_TOKEN"] = env["A2A_TOKEN"]
            for key in ("MCP_AUTH_TOKEN", "CANAUX_MCP_API_KEY"):
                env[key] = "${MCP_API_KEY:?Set MCP_API_KEY in compose.env}"
        if env:
            service["environment"] = env
    print(yaml.safe_dump({"services": services}, sort_keys=False))


if __name__ == "__main__":
    main()

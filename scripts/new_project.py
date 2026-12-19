"""Scaffold a new automation project from the kit.

    python scripts/new_project.py <dest_dir> --name "Project Name" --package pkgname

Copies (vendors) autokit, the doc templates and a test skeleton into dest_dir, filling placeholders.
Vendoring keeps each project self-contained: no package install and no shared dependency.
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
DOCS = ["DEPLOYMENT.md", "RUNBOOK.md", "LIMITATIONS_AND_COSTS.md", "SECURITY.md"]


def fill(text, values):
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("dest")
    ap.add_argument("--name", required=True)
    ap.add_argument("--package", required=True, help="python package name, e.g. leadflow")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", a.package):
        sys.exit("package must be a lowercase python identifier")
    dest = Path(a.dest)
    if dest.exists() and any(dest.iterdir()) and not a.force:
        sys.exit(f"{dest} is not empty (use --force)")
    dest.mkdir(parents=True, exist_ok=True)
    values = {"PROJECT_NAME": a.name, "ENTRYPOINT": a.package, "SERVICE": a.package.replace("_", "-")}

    shutil.copytree(KIT / "autokit", dest / "autokit", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    for doc in DOCS:
        (dest / doc).write_text(fill((KIT / "templates" / doc).read_text(encoding="utf-8"), values), encoding="utf-8")
    (dest / "README.md").write_text(fill((KIT / "templates" / "PROJECT_README.md").read_text(encoding="utf-8"), values),
                                    encoding="utf-8")
    pkg = dest / a.package
    pkg.mkdir(exist_ok=True)
    (pkg / "__init__.py").touch()
    (dest / "tests").mkdir(exist_ok=True)
    (dest / "tests" / "__init__.py").touch()
    (dest / ".env.example").write_text("# Copy to .env for local testing. Production: use a secret manager.\n",
                                       encoding="utf-8")
    (dest / ".gitignore").write_text(".env\n__pycache__/\n*.pyc\nvar/\n", encoding="utf-8")
    (dest / "deploy").mkdir(exist_ok=True)
    (dest / "deploy" / f"{values['SERVICE']}.service").write_text(fill(SYSTEMD, values), encoding="utf-8")
    (dest / "Procfile").write_text(f"web: python -m {a.package} serve --host 0.0.0.0 --port $PORT\n", encoding="utf-8")
    print(f"Scaffolded {a.name} in {dest}")


SYSTEMD = """[Unit]
Description={{PROJECT_NAME}}
After=network-online.target

[Service]
User=automation
WorkingDirectory=/opt/{{SERVICE}}
EnvironmentFile=/etc/{{SERVICE}}.env
ExecStart=/usr/bin/python3 -m {{ENTRYPOINT}} serve --host 127.0.0.1 --port 8080
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/opt/{{SERVICE}}/var

[Install]
WantedBy=multi-user.target
"""

if __name__ == "__main__":
    main()

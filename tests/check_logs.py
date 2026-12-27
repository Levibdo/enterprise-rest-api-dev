"""Consome logs por pipe sem reenviar seu conteúdo ao console."""
import os
import re
import sys

secrets = [os.environ[key] for key in
           ("JWT_SECRET", "POSTGRES_PASSWORD", "API_DB_PASSWORD", "E2E_PASSWORD")]
sensitive = re.compile(r"\$argon2id\$|eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+|authorization:\s*bearer", re.I)
seen = False
for line in sys.stdin:
    seen = True
    if sensitive.search(line) or any(value in line for value in secrets):
        raise SystemExit("Conteúdo sensível nos logs de teste.")
if not seen:
    raise SystemExit("Sem logs para verificar.")

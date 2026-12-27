"""Inspeciona a configuração resolvida sem registrar o ambiente dos serviços."""
import json
import sys


def check(config):
    services = config["services"]
    api, db = services["api"], services["db"]
    ports = api["ports"]
    if len(ports) != 1 or (ports[0]["host_ip"], str(ports[0]["published"]),
                           ports[0]["target"]) != ("127.0.0.1", "8001", 8001):
        raise AssertionError("A API deve publicar somente o loopback em 8001")
    if db.get("ports") or set(db["networks"]) != {"backend"} or not config["networks"]["backend"]["internal"]:
        raise AssertionError("Banco fora da rede interna")
    if not any(v["type"] == "volume" and v["source"] == "data" for v in db["volumes"]):
        raise AssertionError("Volume de dados ausente")
    if config["volumes"]["data"]["name"] != config["name"] + "_data":
        raise AssertionError("Volume fora do projeto")
    if not api["read_only"] or "ALL" not in api["cap_drop"]:
        raise AssertionError("Privilégios excessivos na API")
    if not api["healthcheck"]["test"] or not db["healthcheck"]["test"]:
        raise AssertionError("Healthcheck ausente")
    if "JWT_SECRET" in db["environment"] or "POSTGRES_PASSWORD" in api["environment"]:
        raise AssertionError("Credenciais compartilhadas indevidamente")


if __name__ == "__main__":
    check(json.load(sys.stdin))

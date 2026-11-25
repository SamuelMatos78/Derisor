"""Immutable strategy revisions shared by the editor, Buyer and learning API."""
from contextlib import contextmanager
from copy import deepcopy
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

DATA = Path(__file__).resolve().parents[1] / "human_data/buyer"
SECTIONS = ("policies", "graph_edits", "skips")


class RevisionConflict(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def atomic_json(path, value):
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def store(data=DATA):
    from .policies import PATH
    paths = {name: data / f"{name}.json" for name in SECTIONS}
    if data == DATA:
        paths["policies"] = PATH
    defaults = {name: json.loads(path.read_text(encoding="utf-8")) for name, path in paths.items()}
    path = data / "profiles.json"
    if not path.exists():
        return {"schema_version": 1, "active_profile": "padrão", "profiles": {
            "padrão": {"revision": 1, **defaults}}}
    saved = json.loads(path.read_text(encoding="utf-8"))
    if saved.get("schema_version") != 1 or saved.get("active_profile") not in saved.get("profiles", {}):
        raise ValueError("Arquivo de perfis inválido.")
    saved["profiles"] = {name: {**defaults, **entry} for name, entry in saved["profiles"].items()}
    return saved


def snapshot(name=None, data=DATA, *, revision=None):
    saved = store(data)
    name = name or saved["active_profile"]
    if name not in saved["profiles"]:
        raise ValueError("Perfil desconhecido.")
    entry = saved["profiles"][name]
    if revision is not None and entry["revision"] != revision:
        entry = next((item for item in entry.get("history", []) if item["revision"] == revision), None)
        if entry is None:
            raise ValueError("Revisão desconhecida.")
    content = {key: entry[key] for key in SECTIONS}
    return {"name": name, "revision": entry["revision"],
            "hash": sha256(canonical(content).encode()).hexdigest(), **content}


@contextmanager
def locked(data):
    with (data / ".profiles.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def publish(name, expected, sections=None, *, activate=True, restore=None, receipt=None,
            fingerprint=None, data=DATA):
    """Create a revision with an optional durable idempotency receipt."""
    if (not isinstance(name, str) or not re.fullmatch(r"[\w -]{1,48}", name)
            or name != name.strip() or name in ("__proto__", "constructor", "prototype")):
        raise ValueError("Nome de perfil inválido.")
    from .graph import validate_editor_data
    from .policies import validate
    with locked(data):
        saved = store(data)
        if receipt and receipt in saved.get("receipts", {}):
            prior = saved["receipts"][receipt]
            if prior["fingerprint"] != fingerprint:
                raise RevisionConflict("A chave já foi usada com outra seleção.")
            return prior
        previous = saved["profiles"].get(name)
        actual = previous["revision"] if previous else 0
        if type(expected) is not int or expected != actual:
            raise RevisionConflict("O perfil mudou desde o carregamento. Atualize a tela.")
        if restore is not None:
            revisions = [entry for entry in (previous or {}).get("history", []) if entry["revision"] == restore]
            if not revisions:
                raise ValueError("Revisão indisponível para restauração.")
            sections = revisions[-1]
        validate(sections["policies"])
        validate_editor_data(sections["graph_edits"])
        if sections["skips"].get("schema_version") != 1:
            raise ValueError("Esquema de tags inválido.")
        history = list(previous.get("history", [])) if previous else []
        if previous:
            history.append({key: previous[key] for key in ("revision", *SECTIONS)})
        entry = {"revision": actual + 1, **{key: deepcopy(sections[key]) for key in SECTIONS},
                 "history": history}
        saved["profiles"][name] = entry
        if activate:
            saved["active_profile"] = name
        result = {"profile": name, "profile_revision": entry["revision"],
                  "active_profile": saved["active_profile"]}
        if receipt:
            result["fingerprint"] = fingerprint
            saved.setdefault("receipts", {})[receipt] = result
        atomic_json(data / "profiles.json", saved)
        return result

"""Use the installed public converter with this process's current C engine.

The Bridge still owns observations, revision checks and action dispatch. Its
long-lived /decision process must not select an older, already-loaded scorer.
"""
from functools import lru_cache
import hashlib
import importlib.util
import os
from pathlib import Path

import derrisor as drs
from .balatrobot import InvalidState

ROOT = Path(__file__).resolve().parents[1]


def converter():
    project = Path(os.environ.get("DERISOR_BRIDGE_PROJECT",
                                 ROOT / "bridge"))
    return _converter((project / "engine_adapter.py").resolve())


@lru_cache(maxsize=2)
def _converter(path):
    if not path.is_file():
        raise InvalidState("Local C conversion needs DERISOR_BRIDGE_PROJECT/engine_adapter.py")
    source = path.read_bytes()
    spec = importlib.util.spec_from_file_location("pairplay._public_converter", path)
    adapter = importlib.util.module_from_spec(spec)
    # Reuse its public-data contract without writing external bytecode files.
    exec(compile(source, str(path), "exec"), adapter.__dict__)
    adapter.source_sha256 = hashlib.sha256(source).hexdigest()
    return adapter


@lru_cache(maxsize=1)
def runtime():
    if Path(drs.__file__).resolve() != ROOT / "derrisor.py":
        raise InvalidState("Pairplay must load derrisor.py from its own repository")
    lib = drs._lib()
    if not hasattr(lib, "drs_forbid_repeat_hand_types"):
        raise InvalidState("The loaded C engine predates the discard correction; run make all and restart pairplay")
    path = Path(lib._name).resolve()
    adapter = converter()
    return dict(provider="local_c", library=str(path),
                library_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                python=str(Path(drs.__file__).resolve()),
                converter=adapter.__file__, converter_sha256=adapter.source_sha256)


def decision(snapshot, policy):
    revision = snapshot.get("action_revision")
    if type(revision) is not int or revision < 0:
        raise InvalidState("Local C decision needs the observed action revision")
    provenance = runtime()
    adapter = converter()
    try:
        result = adapter.choose(snapshot, ROOT, **policy)
    except (adapter.SnapshotError, drs.Error) as error:
        raise InvalidState(str(error)) from error
    result["engine_runtime"] = dict(provenance)
    return dict(schema_version=1, action_revision=revision, decision=result)

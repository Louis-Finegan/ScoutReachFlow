"""Compatibility imports for previous package names.

New integrations should import scoutreachflow. Aliases share the same module
objects, so old imports and patch targets do not create a second runtime or ledger.
Importing these modules never connects to providers or a mailbox.
"""
import importlib as _importlib
import sys as _sys

from scoutreachflow import __version__

for _name in ("core", "web", "agents", "attachments", "store", "mail", "pipeline", "locking", "cli"):
    _module = _importlib.import_module("scoutreachflow." + _name)
    _sys.modules[__name__ + "." + _name] = _module
    globals()[_name] = _module

del _name, _module, _importlib, _sys

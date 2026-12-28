"""
Backwards-compatibility alias: `integral_cli.docker_mgr` *is* `integral.core.docker`.

The module is aliased, not copied, so there is only one implementation to fix and
`monkeypatch.setattr(integral_cli.docker_mgr, ...)` still patches the code that runs.
"""

import sys

from integral.core import docker as _impl

sys.modules[__name__] = _impl

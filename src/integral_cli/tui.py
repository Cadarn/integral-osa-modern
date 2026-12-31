"""
Backwards-compatibility alias: `integral_cli.tui` *is* `integral.cli.tui.app`.

The module is aliased, not copied, so there is only one implementation to fix and
`monkeypatch.setattr(integral_cli.tui, ...)` still patches the code that runs.
"""

import sys

from integral.cli.tui import app as _impl

sys.modules[__name__] = _impl

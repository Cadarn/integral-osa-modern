"""
Backwards-compatibility alias: `integral_cli.config` *is* `integral.core.config`.

`integral.core` re-exports the `config` object under the same name as the module, so the module
itself has to be looked up by its full name.
"""

import importlib
import sys

sys.modules[__name__] = importlib.import_module("integral.core.config")

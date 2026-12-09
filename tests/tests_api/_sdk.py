"""The installed chickenstats-api SDK's version, for tests that need 0.3.7's ID page envelope.

Remove this module and its skips once pyproject.toml requires chickenstats-api 0.3.7.
"""

import chickenstats_api

SDK_VERSION = tuple(int(part) for part in chickenstats_api.__version__.split(".")[:3])
HAS_IDS_ENVELOPE = SDK_VERSION >= (0, 3, 7)

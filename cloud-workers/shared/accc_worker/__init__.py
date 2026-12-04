"""Worker runtime for the AI Content Command Centre.

Standard library only (Python 3.10+), so it can run on the local PC and inside free
cloud notebooks without dependency conflicts.
"""

from __future__ import annotations

__version__ = "0.1.0"

#: Version tag of the job manifest format this runtime understands.
PROTOCOL = "accc.job/1"

__all__ = ["PROTOCOL", "__version__"]

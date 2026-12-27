"""SHADOW: a personal, permission-gated, multi-agent assistant for Windows."""
import os

# One maths thread is enough here and avoids reserving about 350 MB for buffers.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import truststore  # noqa: E402

truststore.inject_into_ssl()  # use Windows' own certificate checks

__version__ = "0.1.0"

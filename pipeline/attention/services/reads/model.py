"""The model builders: one function per API section. Every derivation and label is made
here, display-ready; presence filters here, server-side. Split by builder family:
labels, verbs, items, sections. This module re-exports the whole surface, so existing
imports are unchanged."""

from __future__ import annotations

from datetime import datetime, timedelta  # noqa: F401

from attention.domain import attention as dom  # noqa: F401
from attention.services.dispatch import dispatch as dispatch_mod  # noqa: F401
from attention.services.waits import basis, engine, fulfillment  # noqa: F401
from attention.services.waits import facts as facts_mod  # noqa: F401
from attention.settings import Settings  # noqa: F401

from .items import *  # noqa: F401,F403
from .items import _live_items  # noqa: F401
from .labels import *  # noqa: F401,F403
from .labels import _iso, _kind_label  # noqa: F401
from .sections import *  # noqa: F401,F403
from .verbs import *  # noqa: F401,F403
from .verbs import _shadow_hint, _verb_entry  # noqa: F401

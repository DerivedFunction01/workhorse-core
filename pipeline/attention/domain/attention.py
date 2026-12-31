"""Pure domain rules for owner-attention. Plain dicts in, plain values out; labels live
in services. Split along its seams: catalogs, fields_templates, rules, logic, and
stop_verdict. This module re-exports the whole surface."""

from __future__ import annotations

from datetime import datetime, time, timedelta  # noqa: F401

from .catalogs import *  # noqa: F401,F403
from .catalogs import _code  # noqa: F401
from .fields_templates import *  # noqa: F401,F403
from .fields_templates import _field, _template  # noqa: F401
from .logic import *  # noqa: F401,F403
from .logic import _where_classes  # noqa: F401
from .presence import *  # noqa: F401,F403
from .rules import *  # noqa: F401,F403
from .rules import _action_rule, _rule  # noqa: F401
from .stop_verdict import *  # noqa: F401,F403

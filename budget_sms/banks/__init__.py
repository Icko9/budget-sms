"""Known card message templates, tried in order.

To add a bank: copy unibank.py, write the regex for its text, add its
TEMPLATES here, and add a few fake messages to tests/test_parser.py.
"""
from . import halkbank, unibank
from .common import Template

TEMPLATES: list[Template] = [*halkbank.TEMPLATES, *unibank.TEMPLATES]

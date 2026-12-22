"""FORGE."""

# The rule reader (ai.py, everyday*.py) tries a few thousand regular expressions on a request. Python keeps the last 512
# compiled ones, so each request compiled thousands again.
import re as _re

if hasattr(_re, "_MAXCACHE"):
    _re._MAXCACHE = max(_re._MAXCACHE, 20_000)

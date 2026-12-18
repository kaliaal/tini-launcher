"""Crash diagnosis agent for tini launcher.

Claude reads a scrubbed Wine/DXVK crash log, calls a few local tools
(the rule-based classifier, the preset library, a fix-notes file) and
returns a JSON diagnosis. See agent/README.md.
"""

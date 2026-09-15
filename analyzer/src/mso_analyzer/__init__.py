"""Local-first music scene analysis.

Read-only by construction: nothing below a scan root is created, moved, or
rewritten. Classification is explainable rule evidence first; audio analysis is
an optional, separately switched layer.
"""

__all__ = ["export", "genres", "organize", "presets", "tags"]

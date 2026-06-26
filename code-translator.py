#!/usr/bin/env python
"""Convenience launcher so `python code-translator.py ...` works without installing.

The real implementation lives in the importable ``code_translator`` package; this file
just forwards to its CLI. Prefer the installed console scripts (`code-translator`,
`code-translator-mcp`) once the package is installed via `pip install -e .`.
"""

from code_translator.cli import main

if __name__ == "__main__":
    main()

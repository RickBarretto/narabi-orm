"""Apply prepared migrations and manage durable history.

Core owns the transaction and runs schema edits and historical data steps
in order. History advances after the edits and final drift checks succeed.

>>> from narabi.core.migrations import apply_pending
>>> from .history import apply_pending as implementation
>>> assert apply_pending is implementation
"""

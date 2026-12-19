"""Jester's heads-up display: orb, status pill, step panel and ghost cursor.

Painting lives in view classes that draw onto any QPainter and are driven by an
explicit clock (``tick(dt)``), so the same code renders the live, transparent
windows and the offline demo recordings.
"""

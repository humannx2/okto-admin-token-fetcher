"""Publish Claude-generated HP / On the Radar cards to the homepage carousels.

A command-line client of the local Flask tool (``app.py``): it uploads each
card's light/dark PNG pair, builds the SDUI ``@{theme}`` image link and the
token deeplink, and replaces an existing card in the HomePage Cards or On the
Radar carousel. See ``publish_cards.py`` and
``docs/superpowers/specs/2026-12-15-publish-cards-design.md``.
"""

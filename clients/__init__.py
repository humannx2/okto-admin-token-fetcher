"""Upstream HTTP clients: thin wrappers around external APIs.

Each function in this package returns plain Python data (or `None` on
failure) and never raises a network error to its caller — the services
layer above decides how to surface upstream failures to the user.
"""

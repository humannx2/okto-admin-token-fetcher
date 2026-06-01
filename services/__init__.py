"""Service layer: orchestration over upstream clients.

Functions here return plain Python values (data, status code, error
string) so route handlers stay thin and services stay unit-testable
without a Flask app context.
"""

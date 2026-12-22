"""Repeatable generated cases by default. Explore fresh ones with
`pytest --hypothesis-profile=explore`."""

from hypothesis import settings

settings.register_profile("fixed", max_examples=300, derandomize=True, deadline=None)
settings.register_profile("explore", max_examples=5000, deadline=None)
settings.load_profile("fixed")

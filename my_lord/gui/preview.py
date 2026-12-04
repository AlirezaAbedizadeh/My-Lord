"""Preview the My Lord court without connecting to a model."""

from .court import CourtMock

if __name__ == "__main__":
    CourtMock().run()

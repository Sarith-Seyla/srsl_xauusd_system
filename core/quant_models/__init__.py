"""Live quantitative output is the rules score.

Trained models stay in ``ml`` until a walk-forward result is explicitly promoted.
Nothing in this package invents a win probability.
"""

from ml.registry import registry

__all__ = ["registry"]

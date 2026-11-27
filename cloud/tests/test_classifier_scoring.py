import pytest

from compat import classifier, scoring

from .samples import LOGS


@pytest.mark.parametrize("expected", sorted(LOGS))
def test_each_sample_maps_to_its_pattern(expected):
    assert classifier.classify(LOGS[expected])["pattern"] == expected


def test_missing_dll_names_the_dll():
    out = classifier.classify(LOGS["missing_dll"])
    assert "vcruntime140_1.dll" in out["suggestion"]


def test_anti_cheat_beats_generic_page_fault():
    out = classifier.classify(LOGS["anti_cheat"])
    assert out["pattern"] == "anti_cheat" and out["try_preset"] is None


def test_every_pattern_has_a_sample():
    assert set(classifier.PATTERN_NAMES) == set(LOGS)


def test_wilson_prefers_evidence_over_ratio():
    assert scoring.wilson_lower_bound(95, 5) > scoring.wilson_lower_bound(9, 1) > \
        scoring.wilson_lower_bound(1, 0)
    assert scoring.wilson_lower_bound(0, 0) == 0.0


def test_best_needs_min_samples():
    items = [{"config_hash": "a", "successes": 4, "crashes": 0},
             {"config_hash": "b", "successes": 6, "crashes": 3}]
    assert scoring.best(items)["config_hash"] == "b"
    assert scoring.best(items[:1]) is None

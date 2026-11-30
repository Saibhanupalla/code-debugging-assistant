from app.services.calibration import ConfidenceFeatures, LogisticCalibrator


def features(value: float) -> ConfidenceFeatures:
    return ConfidenceFeatures(
        localization_confidence=value,
        citation_coverage=value,
        hard_gate_ratio=value,
        patch_size_score=value,
        attempt_score=value,
    )


def test_calibrator_learns_and_round_trips(tmp_path):
    calibrator = LogisticCalibrator(weights=[0.0] * 5)
    calibrator.fit(
        [features(0.0), features(0.1), features(0.9), features(1.0)],
        [0, 0, 1, 1],
    )

    assert calibrator.predict(features(0.95)) > calibrator.predict(features(0.05))

    path = tmp_path / "calibration.json"
    calibrator.save(path)
    loaded = LogisticCalibrator.load(path)

    assert loaded.predict(features(0.8)) == calibrator.predict(features(0.8))

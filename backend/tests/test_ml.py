import numpy as np
import pandas as pd
from app.machine_learning.features import FEATURES, enrich, dataset, purged_partitions
from app.machine_learning.models import train_models, predict


def test_feature_causality_and_purge(candles):
    full, prefix = enrich(candles), enrich(candles.iloc[:701])
    pd.testing.assert_frame_equal(full.iloc[:701], prefix)
    d = dataset(candles, 5)
    assert d.time.max() == candles.time.iloc[-6]
    parts = list(purged_partitions(1000, 5).values())
    for (_, end), (start, _) in zip(parts, parts[1:]):
        assert start - (end - 1) > 5
    assert not any('target' in key for key in FEATURES)


def test_training_real_probabilities_and_preprocessing(candles):
    bundle = train_models(candles, 'BTCUSDT', '1m', 60, persist=False)
    row = enrich(candles).tail(1)
    p = predict(bundle, row)
    assert p.shape == (1, 3)
    assert np.isclose(p.sum(), 1)
    assert (p >= 0).all()
    metadata = bundle['metadata']
    assert all(metadata['models'][name]['test']['samples'] > 0 for name in ['logistic', 'random_forest', 'xgboost'])
    train_end = metadata['partitions']['train']['last_time']
    assert train_end < metadata['partitions']['calibrate']['first_time']
    trained_pipeline = bundle['model'].estimator.estimator
    source = dataset(candles)
    expected = source[source.time <= train_end][FEATURES].mean().to_numpy()
    np.testing.assert_allclose(trained_pipeline.named_steps['scale'].mean_, expected)

from datetime import datetime, timezone
import uuid
import joblib
import numpy as np
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import accuracy_score, precision_recall_fscore_support, confusion_matrix, log_loss
from sklearn.inspection import permutation_importance
from xgboost import XGBClassifier
from app.core.config import ROOT
from app.machine_learning.features import FEATURES, dataset, purged_partitions


def estimator(name, variant=0):
    if name == 'logistic':
        model = LogisticRegression(C=[.1, 1.][variant], max_iter=1000, random_state=42)
    elif name == 'random_forest':
        model = RandomForestClassifier(n_estimators=100, max_depth=[4, 7][variant], min_samples_leaf=10, n_jobs=1, random_state=42)
    elif name == 'xgboost':
        model = XGBClassifier(n_estimators=100, max_depth=[2, 4][variant], learning_rate=.05, subsample=.85, colsample_bytree=.85, random_state=42, n_jobs=2, objective='multi:softprob', num_class=3, eval_metric='mlogloss')
    else:
        raise ValueError('Unsupported model')
    return Pipeline([('impute', SimpleImputer(strategy='median')), ('scale', StandardScaler()), ('model', model)])


def evaluate(y, probabilities):
    pred = probabilities.argmax(axis=1)
    precision, recall, f1, _ = precision_recall_fscore_support(y, pred, average='macro', zero_division=0)
    onehot = np.eye(3)[np.asarray(y, dtype=int)]
    confidence = probabilities.max(axis=1)
    ece = 0.
    bins = []
    for lower in np.arange(0, 1, .1):
        mask = (confidence >= lower) & (confidence < lower + .1 + (1e-10 if lower > .89 else 0))
        if mask.any():
            acc, conf = float((pred[mask] == np.asarray(y)[mask]).mean()), float(confidence[mask].mean())
            ece += mask.mean() * abs(acc - conf)
            bins.append({'confidence': conf, 'accuracy': acc, 'count': int(mask.sum())})
    return {'accuracy': float(accuracy_score(y, pred)), 'precision': float(precision), 'recall': float(recall), 'f1': float(f1),
            'log_loss': float(log_loss(y, probabilities, labels=[0, 1, 2])), 'brier': float(np.mean(np.sum((probabilities - onehot) ** 2, axis=1))),
            'ece': float(ece), 'calibration_bins': bins, 'confusion_matrix': confusion_matrix(y, pred, labels=[0, 1, 2]).tolist(), 'samples': len(y)}


def ensure_classes(y):
    if set(y.astype(int)) != {0, 1, 2}:
        raise ValueError('Each training and calibration partition needs DOWN, NEUTRAL and UP labels; fetch more history or change threshold')


def fit_calibrated(train, cal, name, variant):
    ensure_classes(train.target)
    ensure_classes(cal.target)
    base = estimator(name, variant).fit(train[FEATURES], train.target.astype(int))
    model = CalibratedClassifierCV(FrozenEstimator(base), method='sigmoid')
    model.fit(cal[FEATURES], cal.target.astype(int))
    return model


def train_models(frame, symbol, interval, step, horizon=5, threshold=.004, names=None, persist=True):
    d = dataset(frame, horizon, threshold, step)
    if len(d) < 600:
        raise ValueError(f'Need at least 600 usable labeled rows after warmup; available {len(d)}. Download at least 1200 candles.')
    partitions = purged_partitions(len(d), horizon)
    segments = {k: d.iloc[a:b] for k, (a, b) in partitions.items()}
    train, tune, cal, test = [segments[k] for k in ['train', 'tune', 'calibrate', 'test']]
    ensure_classes(train.target)
    reports, fitted = {}, {}
    for name in names or ['logistic', 'random_forest', 'xgboost']:
        choices = []
        for variant in range(2):
            base = estimator(name, variant).fit(train[FEATURES], train.target.astype(int))
            choices.append(evaluate(tune.target, base.predict_proba(tune[FEATURES]))['f1'])
        variant = int(np.argmax(choices))
        model = fit_calibrated(train, cal, name, variant)
        probabilities = model.predict_proba(test[FEATURES])
        folds = []
        # Independent expanding-window folds. Local tune/cal/test are chronological and purged.
        for fraction in [.45, .60, .75]:
            end = int(len(d) * fraction)
            cal_start, test_start = end, end + int(len(d) * .08)
            test_end = min(len(d), test_start + int(len(d) * .08))
            fold_train = d.iloc[:end - horizon]
            fold_cal = d.iloc[cal_start:test_start - horizon]
            fold_test = d.iloc[test_start:test_end]
            try:
                fold_model = fit_calibrated(fold_train, fold_cal, name, variant=0)
                report = evaluate(fold_test.target, fold_model.predict_proba(fold_test[FEATURES]))
                folds.append({'train_rows': len(fold_train), 'test_start': int(fold_test.time.iloc[0]), **report})
            except ValueError as exc:
                folds.append({'unavailable': str(exc)})
        # Held-out importance describes the evaluation set; it is never used for tuning.
        importance = permutation_importance(model, test[FEATURES], test.target.astype(int), n_repeats=3, random_state=42, scoring='f1_macro', n_jobs=1)
        reports[name] = {'validation_f1': choices[variant], 'variant': variant, 'test': evaluate(test.target, probabilities),
                         'walk_forward': folds, 'feature_importance': dict(zip(FEATURES, importance.importances_mean.tolist()))}
        fitted[name] = model
    selected = max(reports, key=lambda k: reports[k]['validation_f1'])
    version = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    # Last calibration label requires horizon bars; reject historical use before this time.
    observed_until = int(cal.time.iloc[-1] + horizon * step + step)
    metadata = {'version': version, 'symbol': symbol, 'interval': interval, 'horizon': horizon, 'threshold': threshold, 'selected_model': selected,
                'dataset_rows': len(d), 'partitions': {k: {'rows': len(v), 'first_time': int(v.time.iloc[0]), 'last_time': int(v.time.iloc[-1])} for k, v in segments.items()},
                'trained_observed_until': observed_until, 'evaluation_end': int(test.time.iloc[-1] + horizon * step), 'models': reports,
                'selection': 'validation F1 only; test metrics not used in selection', 'labels': ['DOWN', 'NEUTRAL', 'UP'], 'seed': 42,
                'data_sources': sorted(frame.source.unique().tolist()) if 'source' in frame else ['Caller-supplied OHLCV (unverified)'],
                'reference_mean': d.iloc[:partitions['train'][1]][FEATURES].mean().to_dict(), 'reference_std': d.iloc[:partitions['train'][1]][FEATURES].std().replace(0, 1).to_dict()}
    bundle = {'model': fitted[selected], 'metadata': metadata}
    if persist:
        path = ROOT / 'models' / f'{symbol}_{interval}_{version}.joblib'
        joblib.dump(bundle, path)
        metadata['path'] = path.name
    return bundle


def predict(bundle, enriched):
    if enriched[FEATURES].isna().any().any():
        raise ValueError('Model features unavailable; more completed candles required')
    return bundle['model'].predict_proba(enriched[FEATURES])


def monitor(bundle, frame, step):
    m = bundle['metadata']
    d = dataset(frame, m['horizon'], m['threshold'], step)
    d = d[d.time > m['evaluation_end']].tail(100)
    if len(d) < 30:
        return {'status': 'insufficient_forward_labels', 'samples': len(d), 'degraded': False}
    report = evaluate(d.target, predict(bundle, d))
    reference = m['models'][m['selected_model']]['test']['f1']
    drift = [k for k in FEATURES if abs(float(d[k].mean()) - m['reference_mean'][k]) > 3 * m['reference_std'][k]]
    degraded = report['f1'] < reference - .15 or len(drift) > 5
    return {'status': 'degraded' if degraded else 'monitoring', 'samples': len(d), 'degraded': degraded, 'metrics': report, 'drifted_features': drift}

"""One row of eval_results (suite, code, planted, found, true positives, recall, precision, met, value, detail)."""


def _nn(x):
    return None if x is None or x != x else float(x)


def _row(suite, code, planted, found, tp, recall, precision, met, value=None, detail=None):
    return (suite, str(code), int(planted), int(found), int(tp), _nn(recall), _nn(precision), bool(met), _nn(value), detail)

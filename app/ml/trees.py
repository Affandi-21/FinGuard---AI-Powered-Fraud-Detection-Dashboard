"""The trained models as plain decision trees, scored in pure Python. scikit-learn and XGBoost are only needed to
TRAIN: the app itself never loads them, so it keeps working where Windows blocks their compiled files.

A tree is a leaf value, or [feature number, limit, tree if value <= limit, tree if value > limit]."""
import json
import math
from array import array


def average_path_length(n):
    """Average depth at which a random tree isolates one of n points (Isolation Forest paper, Liu et al. 2008)."""
    if n <= 1:
        return 0.0
    return 1.0 if n == 2 else 2.0 * (math.log(n - 1) + 0.5772156649015329) - 2.0 * (n - 1) / n


# ---------- scoring ----------
def score(model, rows):
    """A score from 0 (normal) to 1 (suspicious) for every row. The scales of the models are not comparable with each other."""
    kind, trees, out = model["kind"], model["trees"], []
    for row in rows:
        x = array("f", row)                                       # both libraries compare 32-bit numbers
        total = model.get("start", 0.0)
        for node in trees:
            while type(node) is list:
                node = node[2] if x[node[0]] <= node[1] else node[3]
            total += node
        if kind == "isolation_forest":                            # leaf = depth: short paths mean unusual
            out.append(2.0 ** (-total / (len(trees) * model["normal_depth"])))
        elif kind == "random_forest":                             # leaf = share of fraud: the trees vote
            out.append(total / len(trees))
        else:                                                     # xgboost, leaf = log-odds: the trees add up
            out.append(1.0 / (1.0 + math.exp(-total)))
    return out


# ---------- export of a trained model ----------
def _sklearn_tree(tree, leaf):
    left, right, feature, limit = (a.tolist() for a in (tree.children_left, tree.children_right, tree.feature, tree.threshold))

    def build(i, depth):
        if left[i] == -1:
            return leaf(i, depth)
        return [feature[i], limit[i], build(left[i], depth + 1), build(right[i], depth + 1)]
    return build(0, 0)


def from_isolation_forest(model):
    trees = []
    for e in model.estimators_:
        size = e.tree_.n_node_samples.tolist()
        trees.append(_sklearn_tree(e.tree_, lambda i, depth, size=size: depth + average_path_length(size[i])))
    return {"kind": "isolation_forest", "normal_depth": average_path_length(model.max_samples_), "trees": trees}


def from_random_forest(model):
    trees = []
    for e in model.estimators_:
        value = e.tree_.value[:, 0, :].tolist()
        trees.append(_sklearn_tree(e.tree_, lambda i, _, value=value: value[i][1] / sum(value[i])))
    return {"kind": "random_forest", "trees": trees}


def from_xgboost(model):
    import numpy as np
    learner = json.loads(model.get_booster().save_raw("json"))["learner"]
    base = float(learner["learner_model_param"]["base_score"].strip("[]"))
    trees = []
    for t in learner["gradient_booster"]["model"]["trees"]:
        left, right, feature, limit = t["left_children"], t["right_children"], t["split_indices"], t["split_conditions"]

        def build(i):
            if left[i] == -1:
                return limit[i]
            # XGBoost goes left if value < limit: the same as value <= the next smaller 32-bit number
            return [feature[i], float(np.nextafter(np.float32(limit[i]), np.float32(-np.inf))), build(left[i]), build(right[i])]
        trees.append(build(0))
    return {"kind": "xgboost", "start": math.log(base / (1 - base)), "trees": trees}

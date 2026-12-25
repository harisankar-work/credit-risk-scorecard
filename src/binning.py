"""Weight of evidence (WoE) bins for one feature at a time, learned from train only.

How a numeric feature is binned:
1. Cut it into many small groups with about the same number of loans.
2. Merge neighbours until the default rate only rises, or only falls. Try both
   directions and keep the one with the higher information value (IV).
3. Merge groups that are too small or that lack good or bad loans.
4. While there are too many bins, merge the two neighbours that lose the least IV.

Merging neighbours averages their default rates, so steps 3 and 4 can't undo step 2.
Categories follow steps 3 and 4 after rare ones are grouped and the rest are sorted
by default rate. Missing values always get their own bin.

Merging can hide a leak: a group where every loan defaulted disappears into its
neighbour and the IV looks harmless. `one_sided` records that this happened.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

MISSING = "Missing"
RARE = "(rare)"  # brackets keep it apart from real categories such as "other"

Group = tuple[int, int]  # loans, defaults


@dataclass(frozen=True)
class Binning:
    """Fitted bins. Scoring new loans reads these and never changes them."""

    feature: str
    table: pd.DataFrame  # one row per bin, the missing bin last
    one_sided: bool  # a large group had only good or only bad loans. Investigate it
    edges: np.ndarray | None = None  # numeric: upper limit of every bin but the last
    categories: dict[str, int] | None = None  # categorical: category to bin number

    @property
    def iv(self) -> float:
        return float(self.table["iv"].sum())

    def assign(self, values: pd.Series) -> np.ndarray:
        """Bin number for each value.

        A category never seen in train joins the rare group, or gets -1 if there is none.
        """
        missing_bin = len(self.table) - 1
        if self.edges is not None:
            numbers = _to_numbers(values)
            bins = np.searchsorted(self.edges, numbers, side="left")
            return np.where(np.isnan(numbers), missing_bin, bins)
        unseen = self.categories.get(RARE, -1)
        bins = values.map(self.categories).fillna(unseen)
        return np.where(_is_blank(values), missing_bin, bins).astype(int)

    def transform(self, values: pd.Series) -> np.ndarray:
        """WoE for each value. Position -1 scores 0, which means average risk."""
        woe = np.append(self.table["woe"].to_numpy(), 0.0)
        return woe[self.assign(values)]


def _to_numbers(values: pd.Series) -> np.ndarray:
    return pd.to_numeric(values).to_numpy(dtype=float, na_value=np.nan)


def _is_blank(values: pd.Series) -> np.ndarray:
    return (values.isna() | (values == "")).to_numpy(dtype=bool)


def _check_inputs(values: pd.Series, target: pd.Series) -> np.ndarray:
    if len(values) != len(target):
        raise ValueError("Feature and target have different lengths")
    if not target.isin([0, 1]).all():
        raise ValueError("Target must contain only 0 and 1")
    if target.nunique() != 2:
        raise ValueError("Target needs both good and bad loans")
    return target.to_numpy(dtype=int)


def woe_table(loans: list[int], defaults: list[int]) -> pd.DataFrame:
    """WoE and IV per bin, as defined in docs/MODEL_SPEC.md. Positive WoE is safer.

    A bin without any good or any bad loans has no finite WoE, so it gets 0.
    After merging, only the missing bin can be in that position.
    """
    table = pd.DataFrame({"loans": loans, "defaults": defaults}, dtype=int)
    goods = table["loans"] - table["defaults"]
    good_share = (goods / goods.sum()).to_numpy()
    bad_share = (table["defaults"] / table["defaults"].sum()).to_numpy()
    both = (good_share > 0) & (bad_share > 0)
    table["share"] = table["loans"] / table["loans"].sum()
    table["default_rate"] = table["defaults"] / table["loans"].where(table["loans"] > 0)
    table["woe"] = 0.0
    table.loc[both, "woe"] = np.log(good_share[both] / bad_share[both])
    table["iv"] = (good_share - bad_share) * table["woe"]
    return table


def _rate(group: Group) -> float:
    return group[1] / group[0]


def _has_one_sided(groups: list[Group], min_loans: float) -> bool:
    return any(loans >= min_loans and defaults in (0, loans) for loans, defaults in groups)


def _join(groups: list[Group], ends: list[int], i: int) -> None:
    """Merge group i with group i + 1, in place. `ends` holds each group's last cell."""
    groups[i : i + 2] = [(groups[i][0] + groups[i + 1][0], groups[i][1] + groups[i + 1][1])]
    del ends[i]


def _make_monotonic(cells: list[Group], sign: int) -> tuple[list[Group], list[int]]:
    """Merge neighbours until the rate strictly rises (sign 1) or strictly falls (sign -1)."""
    groups, ends = [], []
    for i, cell in enumerate(cells):
        groups.append(cell)
        ends.append(i)
        while len(groups) > 1 and sign * _rate(groups[-2]) >= sign * _rate(groups[-1]):
            _join(groups, ends, len(groups) - 2)
    return groups, ends


def _merge_small(groups: list[Group], ends: list[int], min_loans: float) -> None:
    """Merge each weak group into the neighbour with the closer default rate."""
    while len(groups) > 1:
        weak = [
            i
            for i, (loans, defaults) in enumerate(groups)
            if loans < min_loans or defaults in (0, loans)
        ]
        if not weak:
            return
        i = min(weak, key=lambda k: groups[k][0])
        neighbours = [k for k in (i - 1, i + 1) if 0 <= k < len(groups)]
        closest = min(neighbours, key=lambda k: abs(_rate(groups[k]) - _rate(groups[i])))
        _join(groups, ends, min(i, closest))


def _limit_count(groups: list[Group], ends: list[int], max_bins: int) -> None:
    """Merge the pair of neighbours that keeps the most IV until few enough bins remain."""
    while len(groups) > max_bins:
        kept = []
        for i in range(len(groups) - 1):
            trial, trial_ends = groups.copy(), ends.copy()
            _join(trial, trial_ends, i)
            kept.append(_iv(trial))
        _join(groups, ends, int(np.argmax(kept)))


def _iv(groups: list[Group]) -> float:
    return woe_table([g[0] for g in groups], [g[1] for g in groups])["iv"].sum()


def _count(cells: np.ndarray, target: np.ndarray, n_cells: int) -> list[Group]:
    loans = np.bincount(cells, minlength=n_cells)
    defaults = np.bincount(cells, weights=target, minlength=n_cells).astype(int)
    return list(zip(loans.tolist(), defaults.tolist(), strict=True))


def _finish(labels: list[str], bins: np.ndarray, target: np.ndarray) -> pd.DataFrame:
    counts = _count(bins, target, len(labels) + 1)
    table = woe_table([c[0] for c in counts], [c[1] for c in counts])
    table.insert(0, "bin", [*labels, MISSING])
    return table


def fit_numeric(values: pd.Series, target: pd.Series, settings: dict) -> Binning:
    """Learn bins for a number. `settings` is the scorecard block of the config."""
    y = _check_inputs(values, target)
    numbers = _to_numbers(values)
    present = ~np.isnan(numbers)
    if not present.any():
        raise ValueError(f"{values.name} has no values to bin")
    known, known_y = numbers[present], y[present]

    # "lower" makes every cut a value that occurs in the data, so no cell is empty.
    shares = np.linspace(0, 1, settings["starting_groups"] + 1)[1:-1]
    cuts = np.unique(np.quantile(known, shares, method="lower"))
    cuts = cuts[cuts < known.max()]
    cells = _count(np.searchsorted(cuts, known, side="left"), known_y, len(cuts) + 1)

    min_loans = settings["min_bin_share"] * len(y)
    missing = (int((~present).sum()), int(y[~present].sum()))
    one_sided = _has_one_sided([missing], min_loans)
    candidates = []
    for sign in (1, -1):
        groups, ends = _make_monotonic(cells, sign)
        one_sided = one_sided or _has_one_sided(groups, min_loans)
        _merge_small(groups, ends, min_loans)
        _limit_count(groups, ends, settings["max_bins"])
        candidates.append((_iv(groups) if len(groups) > 1 else 0.0, ends))
    _, ends = max(candidates, key=lambda candidate: candidate[0])

    edges = cuts[ends[:-1]]
    limits = [f"{edge:g}" for edge in edges]
    if limits:
        middle = [f"{low} to {high}" for low, high in zip(limits, limits[1:], strict=False)]
        labels = [f"<= {limits[0]}", *middle, f"> {limits[-1]}"]
    else:
        labels = ["All values"]
    bins = np.where(present, np.searchsorted(edges, numbers, side="left"), len(labels))
    return Binning(str(values.name), _finish(labels, bins, y), one_sided, edges=edges)


def fit_categorical(values: pd.Series, target: pd.Series, settings: dict) -> Binning:
    """Learn bins for a category. Rare categories are grouped before anything else."""
    y = _check_inputs(values, target)
    present = ~_is_blank(values)
    if not present.any():
        raise ValueError(f"{values.name} has no values to bin")
    min_loans = settings["min_bin_share"] * len(y)

    known = values[present].astype(object)
    sizes = known.value_counts()
    rare = sorted(sizes.index[sizes < min_loans])
    grouped = known.where(~known.isin(rare), RARE)
    stats = pd.DataFrame({"group": grouped, "y": y[present]}).groupby("group")["y"]
    stats = stats.agg(["size", "sum", "mean"]).reset_index().sort_values(["mean", "group"])

    names = stats["group"].tolist()
    groups = list(zip(stats["size"].tolist(), stats["sum"].tolist(), strict=True))
    ends = list(range(len(groups)))
    missing = (int((~present).sum()), int(y[~present].sum()))
    one_sided = _has_one_sided([*groups, missing], min_loans)
    _merge_small(groups, ends, min_loans)
    _limit_count(groups, ends, settings["max_bins"])

    bin_of = {name: int(np.searchsorted(ends, i)) for i, name in enumerate(names)}
    labels = [", ".join(n for n in names if bin_of[n] == b) for b in range(len(ends))]
    categories = bin_of | {name: bin_of[RARE] for name in rare}
    bins = np.where(present, values.map(categories).fillna(-1), len(labels)).astype(int)
    return Binning(str(values.name), _finish(labels, bins, y), one_sided, categories=categories)

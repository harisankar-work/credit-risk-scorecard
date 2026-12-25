"""The project's chart style. Colours stay distinct for colour-blind readers."""

from matplotlib.figure import Figure

from src.config import Config

COLOURS = ["#257de0", "#f47230", "#00b894"]
INK, SOFT_INK, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def new_chart(cfg: Config, title: str, subtitle: str, x_label: str, y_label: str):
    """An empty chart. Synthetic charts say so on the image."""
    fig = Figure(figsize=(9, 5.2), dpi=160, facecolor="white")
    ax = fig.add_axes((0.08, 0.12, 0.83, 0.70))
    if cfg.sample:
        title = f"SYNTHETIC DATA. {title}"
    fig.text(0.08, 0.93, title, fontsize=13, fontweight="bold", color=INK)
    fig.text(0.08, 0.88, subtitle, fontsize=9.5, color=SOFT_INK)
    ax.set_xlabel(x_label, color=SOFT_INK)
    ax.set_ylabel(y_label, color=SOFT_INK)
    ax.yaxis.set_major_formatter("{x:.0%}")
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=SOFT_INK, length=0)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    return fig, ax


def save_charts(cfg: Config, charts: dict[str, Figure]) -> None:
    folder = cfg.path("reports") / "figures"
    folder.mkdir(parents=True, exist_ok=True)
    for file, fig in charts.items():
        fig.savefig(folder / file, metadata={"Software": None})

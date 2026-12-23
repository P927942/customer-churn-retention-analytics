"""One shared look for every chart. Colours were chosen to be colour-blind friendly."""
import matplotlib

matplotlib.use("Agg")  # draw to files, no window needed
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

from src import config

BLUE, ORANGE, AQUA, GREY = "#257de0", "#f47230", "#00b894", "#9c9c9c"
TEXT, MUTED = "#191919", "#666666"
SERIES_COLORS = [BLUE, ORANGE, AQUA]
BLUE_SCALE = LinearSegmentedColormap.from_list("blues", ["#eef5fe", "#84b9f3", "#257de0", "#0e3d7e"])

plt.rcParams.update({
    "figure.dpi": 130, "font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": "#cccccc", "axes.labelcolor": MUTED, "text.color": TEXT,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True, "grid.color": "#ececec",
    "axes.axisbelow": True, "legend.frameon": False, "lines.linewidth": 2,
})


def save_figure(figure, name):
    """Save a chart in reports/figures and free its memory."""
    config.FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    figure.tight_layout()
    figure.savefig(config.FIGURES_DIR / f"{name}.png", bbox_inches="tight")
    plt.close(figure)

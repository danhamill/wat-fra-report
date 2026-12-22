from pathlib import Path
from shutil import copyfile


SYNTHETIC_FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"
SIMULATION = SYNTHETIC_FIXTURES / "SyntheticRain.simulation"
SAMPLER = SYNTHETIC_FIXTURES / "SyntheticRain.hs"
SIMULATION_PATH = Path("wat", "sims", SIMULATION.name)


def _copy_fixture(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    copyfile(source, target)


def build_run(root: Path) -> Path:
    for number in (1, 2):
        sampling = root / f"realization {number}" / f"lifecycle {number}" / "Hydrologic Sampling"
        for extension in ("hsr", "hsx"):
            _copy_fixture(
                SYNTHETIC_FIXTURES / f"SyntheticRain-{number}.{extension}",
                sampling / f"SyntheticRain.{extension}",
            )
    return root


def build_study(root: Path) -> Path:
    _copy_fixture(SIMULATION, root / SIMULATION_PATH)
    _copy_fixture(SAMPLER, root / "hs" / SAMPLER.name)
    build_run(root / "runs" / "Existing_Conditions" / "SyntheticRain")
    return root

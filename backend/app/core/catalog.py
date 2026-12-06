from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2] / "config"

def load_yaml_dir(path: Path):
    items = []
    for file in sorted(path.glob("*.yaml")):
        with file.open(encoding="utf-8") as f:
            items.append(yaml.safe_load(f))
    return items

def departments():
    return load_yaml_dir(ROOT / "departments")

def agents():
    return load_yaml_dir(ROOT / "agents")

def skills():
    return load_yaml_dir(ROOT / "skills")

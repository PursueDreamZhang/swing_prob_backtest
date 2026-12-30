"""集中定义项目路径、原始数据目录与聚合数据输出目录。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config" / "contract_specs.json"
OUTPUT_REPORT_DIR = PROJECT_ROOT / "output"

RAW_DATA_ROOT = Path(
    os.environ.get("SWING_RAW_DATA_ROOT", "/Users/zhangchunfu/my/mac/python/fat_finger_error/data")
).expanduser()
TICK_2026_DIR = RAW_DATA_ROOT / "tick2026"
TICK_ARCHIVE_DIR = RAW_DATA_ROOT / "tick2011-2025"
DAILY_1D_DIR = RAW_DATA_ROOT / "1d_futures"

OUTPUT_DATA_DIR = Path(
    os.environ.get("SWING_OUTPUT_DATA_DIR", "/Users/zhangchunfu/my/mac/python/data")
).expanduser()
BARS_DIR = OUTPUT_DATA_DIR / "bars"
META_DIR = OUTPUT_DATA_DIR / "meta"


@dataclass(frozen=True)
class ContractSpec:
    """单个期货品种的经济参数与交易时段元数据。"""

    symbol: str
    name: str
    exchange: str
    sector: str
    multiplier: int
    tick_size: float
    margin_rate: float
    fee_mode: str
    fee_value: float
    min_open_lots: int = 1
    night_end: str | None = None

    def margin_per_lot(self, price: float) -> float:
        # 消除浮点尾差，避免 75000 × 14% 略大于 10500 而误拒。
        return round(price * self.multiplier * self.margin_rate, 8)

    def size_for_budget(self, price: float, budget: float) -> tuple[float, int]:
        """返回单手常规保证金和计划手数。单手超过预算的 150% 时不准入。"""
        margin = self.margin_per_lot(price)
        if not 0 < margin <= round(budget * 1.5, 8):
            return margin, 0
        return margin, max(1, round(budget / margin))


def load_contract_specs(config_path: Path = CONFIG_PATH) -> dict[str, ContractSpec]:
    """从 JSON 加载品种经济参数表，返回按大写品种代码索引的字典。"""
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    raw_specs = payload["specs"]
    specs: dict[str, ContractSpec] = {}
    for sym, item in raw_specs.items():
        key = sym.upper()
        specs[key] = ContractSpec(
            symbol=key,
            name=item["name"],
            exchange=item["exchange"],
            sector=item["sector"],
            multiplier=int(item["multiplier"]),
            tick_size=float(item["tick_size"]),
            margin_rate=float(item["margin_rate"]),
            fee_mode=item["fee_mode"],
            fee_value=float(item["fee_value"]),
            min_open_lots=int(item.get("min_open_lots", 1)),
            night_end=item.get("night_end"),
        )
    return specs

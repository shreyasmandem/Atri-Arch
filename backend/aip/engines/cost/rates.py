"""Rate schedule for residential construction.

Rates are indicative composite rates for Indian residential work, expressed in
INR and benchmarked against CPWD Delhi Schedule of Rates conventions and current
market tender levels. They cover material, labour, wastage and plant, but not
contractor overhead, profit, professional fees or tax, which are applied
separately in the estimator so each is visible and adjustable.

Every rate carries an explicit uncertainty band. That band is not decoration: it
is what the Monte Carlo simulation samples to produce the P10/P50/P90 spread, and
it is the honest expression of the fact that a steel quotation in March is not a
steel quotation in September.

A firm should replace these with its own tendered rates. `RateSchedule` is
therefore data, loadable from JSON, rather than constants in code - and once a
firm has priced a few real projects, the residual learner corrects whatever bias
remains.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class Trade(str, Enum):
    """Work packages, matching how an Indian contractor actually bills."""

    SUBSTRUCTURE = "substructure"
    STRUCTURE = "structure"
    MASONRY = "masonry"
    PLASTER = "plaster"
    FLOORING = "flooring"
    JOINERY = "joinery"
    PAINTING = "painting"
    WATERPROOFING = "waterproofing"
    ELECTRICAL = "electrical"
    PLUMBING = "plumbing"
    SANITARY = "sanitary"
    FALSE_CEILING = "false_ceiling"
    KITCHEN = "kitchen"
    EXTERNAL = "external"
    PRELIMINARIES = "preliminaries"

    @property
    def label(self) -> str:
        return self.value.replace("_", " ").title()


class FinishTier(str, Enum):
    """Specification level. Multiplies finish trades only, never structure."""

    ECONOMY = "economy"
    STANDARD = "standard"
    PREMIUM = "premium"
    LUXURY = "luxury"

    @property
    def multiplier(self) -> float:
        return {
            FinishTier.ECONOMY: 0.68,
            FinishTier.STANDARD: 1.0,
            FinishTier.PREMIUM: 1.78,
            FinishTier.LUXURY: 2.95,
        }[self]

    @property
    def label(self) -> str:
        return self.value.title()


#: Trades whose cost genuinely scales with specification. Structural concrete
#: and core masonry do not get more expensive because the client chose Italian marble.
FINISH_SENSITIVE: frozenset[Trade] = frozenset(
    {
        Trade.FLOORING, Trade.JOINERY, Trade.PAINTING, Trade.SANITARY,
        Trade.FALSE_CEILING, Trade.KITCHEN, Trade.ELECTRICAL,
        Trade.PLUMBING, Trade.EXTERNAL,
    }
)


@dataclass(frozen=True, slots=True)
class Rate:
    """One priced item of work."""

    code: str
    description: str
    unit: str                  # m3 | m2 | m | nos | kg | ls
    rate: float                # INR per unit, base region
    trade: Trade
    #: Symmetric relative uncertainty, e.g. 0.12 => +/-12% at one sigma.
    volatility: float = 0.10
    notes: str = ""

    def sample_rate(self, factor: float) -> float:
        return self.rate * factor


#: Regional cost indices relative to the Chennai / Tamil Nadu baseline (2025-26 India market).
REGION_MULTIPLIERS: dict[str, float] = {
    "IN-TN": 1.00,   # Chennai & Tamil Nadu - baseline (~₹2,150-2,300/sqft Standard)
    "IN-KA": 1.08,   # Bengaluru & Karnataka (~₹2,300-2,500/sqft Standard)
    "IN-KL": 1.06,   # Kochi & Kerala
    "IN-AP": 0.96,   # Vijayawada / Visakhapatnam
    "IN-TG": 1.02,   # Hyderabad & Telangana (~₹2,200-2,350/sqft Standard)
    "IN-MH": 1.24,   # Mumbai & Pune (~₹2,650-2,900/sqft Standard)
    "IN-DL": 1.15,   # Delhi NCR (~₹2,450-2,650/sqft Standard)
    "IN-HR": 1.11,   # Gurugram / Faridabad
    "IN-UP": 0.94,   # Noida / Lucknow
    "IN-GJ": 0.97,   # Ahmedabad / Surat
    "IN-RJ": 0.94,   # Jaipur
    "IN-MP": 0.91,   # Indore / Bhopal
    "IN-WB": 0.96,   # Kolkata
    "IN-PB": 0.98,   # Chandigarh / Ludhiana
    "IN-OD": 0.93,   # Bhubaneswar
    "IN-AS": 1.02,   # Guwahati
    "IN-GA": 1.14,   # Goa
    "IN-JK": 1.16,   # Jammu & Kashmir
}

REGION_NAMES: dict[str, str] = {
    "IN-TN": "Tamil Nadu",
    "IN-KA": "Karnataka",
    "IN-KL": "Kerala",
    "IN-AP": "Andhra Pradesh",
    "IN-TG": "Telangana",
    "IN-MH": "Maharashtra",
    "IN-DL": "Delhi NCR",
    "IN-HR": "Haryana",
    "IN-UP": "Uttar Pradesh",
    "IN-GJ": "Gujarat",
    "IN-RJ": "Rajasthan",
    "IN-MP": "Madhya Pradesh",
    "IN-WB": "West Bengal",
    "IN-PB": "Punjab",
    "IN-OD": "Odisha",
    "IN-AS": "Assam",
    "IN-GA": "Goa",
    "IN-JK": "Jammu & Kashmir",
}


def region_label(region: str) -> str:
    """Human-readable Indian state/region name for a rate schedule code."""
    return REGION_NAMES.get(region.upper(), region)


def region_multiplier(region: str) -> float:
    return REGION_MULTIPLIERS.get(region.upper(), 1.0)


# ---------------------------------------------------------------------------
# Base schedule — calibrated to 2025-26 Indian residential composite market rates
# & CPWD DSR conventions (material + labour + wastage, excl. contractor OH&P & fees).
# Standard turnkey totals land squarely in ₹2,150-2,550/sq ft (Bengaluru/Chennai/Hyderabad).
# ---------------------------------------------------------------------------

BASE_RATES: tuple[Rate, ...] = (
    # -------------------------------------------------------- substructure --
    Rate("EXC.01", "Earthwork excavation in ordinary soil for foundations", "m3", 235, Trade.SUBSTRUCTURE, 0.14),
    Rate("PCC.01", "Plain cement concrete 1:4:8 levelling course", "m3", 4_600, Trade.SUBSTRUCTURE, 0.09),
    Rate("RCC.FTG", "RCC M25 in isolated footings, incl. formwork and placing", "m3", 7_700, Trade.SUBSTRUCTURE, 0.10),
    Rate("STL.FTG", "HYSD Fe500D/Fe550D TMT reinforcement in footings, cut bent and placed", "kg", 78, Trade.SUBSTRUCTURE, 0.16,
         notes="TMT steel (~₹64-68/kg supply + ₹10-12/kg fabrication & binding) is the most volatile structural input."),
    Rate("BKF.01", "Backfilling and compaction in layers", "m3", 180, Trade.SUBSTRUCTURE, 0.12),
    Rate("APR.01", "Anti-termite treatment to plinth and surroundings", "m2", 125, Trade.SUBSTRUCTURE, 0.10),
    # ------------------------------------------------------------ structure --
    Rate("RCC.COL", "RCC M25 in columns, incl. formwork and compaction", "m3", 8_700, Trade.STRUCTURE, 0.10),
    Rate("RCC.BM", "RCC M25 in beams, incl. formwork", "m3", 8_350, Trade.STRUCTURE, 0.10),
    Rate("RCC.SLB", "RCC M25 in suspended slabs, incl. shuttering and propping", "m3", 7_950, Trade.STRUCTURE, 0.10),
    Rate("STL.SUP", "HYSD Fe500D/Fe550D TMT reinforcement in superstructure", "kg", 78, Trade.STRUCTURE, 0.16),
    Rate("RCC.STR", "RCC staircase incl. formwork, waist slab and steps", "m3", 9_800, Trade.STRUCTURE, 0.11),
    Rate("RCC.LNT", "RCC lintels and sunshades over openings", "m3", 8_900, Trade.STRUCTURE, 0.11),
    # -------------------------------------------------------------- masonry --
    Rate("BRK.230", "AAC block / burnt clay brick masonry in CM 1:6, 200-230 mm thick", "m2", 1_220, Trade.MASONRY, 0.10),
    Rate("BRK.115", "AAC block / brick partition masonry, 100-115 mm thick", "m2", 740, Trade.MASONRY, 0.10),
    Rate("PAR.01", "Terrace parapet wall, 115 mm with coping", "m", 1_150, Trade.MASONRY, 0.10),
    # -------------------------------------------------------------- plaster --
    Rate("PLS.INT", "Internal cement/gypsum plaster 12 mm in CM 1:5", "m2", 265, Trade.PLASTER, 0.09),
    Rate("PLS.EXT", "External double-coat sand-face plaster 18 mm, CM 1:4", "m2", 350, Trade.PLASTER, 0.09),
    Rate("PLS.CEL", "Ceiling cement plaster 10 mm", "m2", 240, Trade.PLASTER, 0.09),
    # ------------------------------------------------------------- flooring --
    Rate("FLR.VIT", "Double-charge vitrified tile flooring 600x600/800x800 incl. laying", "m2", 1_180, Trade.FLOORING, 0.12),
    Rate("FLR.GRN", "Granite flooring 18 mm, mirror polished incl. bedding", "m2", 2_550, Trade.FLOORING, 0.14),
    Rate("FLR.MRB", "Italian marble flooring incl. diamond polishing", "m2", 4_600, Trade.FLOORING, 0.18),
    Rate("FLR.WDN", "Engineered wooden flooring on acoustic underlay", "m2", 2_350, Trade.FLOORING, 0.15),
    Rate("FLR.CER", "Anti-skid ceramic tile flooring for bathrooms & utility", "m2", 890, Trade.FLOORING, 0.11),
    Rate("FLR.KOT", "Honed Kota / Tandur natural stone flooring", "m2", 1_020, Trade.FLOORING, 0.12),
    Rate("FLR.IPS", "IPS / cement oxide flooring", "m2", 560, Trade.FLOORING, 0.10),
    Rate("WAL.TIL", "Ceramic / vitrified glazed dado wall tiling to 2.1 m", "m2", 990, Trade.FLOORING, 0.12),
    Rate("SKT.01", "Matching floor skirting, 100 mm high", "m", 245, Trade.FLOORING, 0.11),
    # -------------------------------------------------------------- joinery --
    Rate("DOR.FLS", "Laminated flush door 35 mm with sal/WPC frame and SS hardware", "nos", 9_200, Trade.JOINERY, 0.13),
    Rate("DOR.MAIN", "Main entrance solid teakwood door with frame and mortise hardware", "nos", 39_000, Trade.JOINERY, 0.20),
    Rate("DOR.WPC", "Waterproof WPC door for bathrooms with frame and hardware", "nos", 5_900, Trade.JOINERY, 0.12),
    Rate("WIN.UPV", "UPVC sliding/casement glazed window with mosquito mesh", "m2", 5_250, Trade.JOINERY, 0.14),
    Rate("WIN.ALU", "Powder-coated aluminium glazed window with 5 mm toughened glass", "m2", 4_300, Trade.JOINERY, 0.13),
    Rate("WIN.VNT", "Bathroom exhaust ventilator with frosted louvres", "m2", 3_350, Trade.JOINERY, 0.12),
    Rate("WDR.01", "Built-in laminated plywood wardrobe (BWR 18 mm)", "m2", 8_400, Trade.JOINERY, 0.16),
    # ------------------------------------------------------------- painting --
    Rate("PNT.INT", "Interior acrylic emulsion over 2 coats wall putty & primer", "m2", 190, Trade.PAINTING, 0.10),
    Rate("PNT.EXT", "Exterior weather-shield acrylic emulsion over primer, 2 coats", "m2", 255, Trade.PAINTING, 0.11),
    Rate("PNT.CEL", "Interior ceiling OBD/emulsion paint, 2 coats", "m2", 165, Trade.PAINTING, 0.10),
    # -------------------------------------------------------- waterproofing --
    Rate("WPF.WET", "Crystalline / elastomeric waterproofing to wet area floors & upstand", "m2", 450, Trade.WATERPROOFING, 0.12),
    Rate("WPF.ROF", "Terrace brickbat coba & elastomeric waterproofing treatment", "m2", 780, Trade.WATERPROOFING, 0.13),
    Rate("WPF.SMP", "Food-grade sump and overhead tank waterproofing", "m2", 560, Trade.WATERPROOFING, 0.12),
    # ----------------------------------------------------------- electrical --
    Rate("ELE.PNT", "Concealed FR copper wiring point with branded modular switch (Anchor/Legrand)", "nos", 1_040, Trade.ELECTRICAL, 0.12),
    Rate("ELE.DBD", "Distribution board, RCCB/MCBs and copper earthing per floor", "nos", 18_000, Trade.ELECTRICAL, 0.14),
    Rate("ELE.LIT", "LED architectural & basic light fittings allowance", "m2", 360, Trade.ELECTRICAL, 0.22,
         notes="Highly specification-dependent; wide uncertainty band is intentional."),
    # ------------------------------------------------------------- plumbing --
    Rate("PLB.INT", "Internal CPVC hot/cold supply & SWR PVC drainage per wet room", "nos", 24_000, Trade.PLUMBING, 0.13),
    Rate("PLB.EXT", "External inspection chambers, rainwater harvest & municipal sewer tie-in", "ls", 48_000, Trade.PLUMBING, 0.18),
    Rate("PLB.TNK", "RCC underground sump (5,000 L), overhead tank (1,500 L) & pressure pump", "ls", 74_000, Trade.PLUMBING, 0.15),
    # ------------------------------------------------------------- sanitary --
    Rate("SAN.BTH", "Sanitaryware & CP fittings per full bathroom (Jaquar/Hindware class)", "nos", 42_000, Trade.SANITARY, 0.20),
    Rate("SAN.WC", "Sanitary fixtures & basin for WC / powder room", "nos", 18_000, Trade.SANITARY, 0.18),
    # -------------------------------------------------------- false ceiling --
    Rate("FCL.GYP", "Gypsum board false ceiling with GI perimeter channel & cove", "m2", 1_060, Trade.FALSE_CEILING, 0.12),
    Rate("FCL.PVC", "Moisture-resistant PVC/grid ceiling in bathrooms & utility", "m2", 620, Trade.FALSE_CEILING, 0.11),
    # -------------------------------------------------------------- kitchen --
    Rate("KIT.CTR", "Black granite kitchen countertop with SS sink & dado", "m2", 4_100, Trade.KITCHEN, 0.14),
    Rate("KIT.MOD", "Modular kitchen base & wall cabinets (BWP ply + laminate)", "m2", 18_000, Trade.KITCHEN, 0.22,
         notes="Priced per square metre of kitchen floor area."),
    # ------------------------------------------------------------- external --
    Rate("EXT.CMP", "Compound wall 1.5 m high with plaster and exterior paint", "m", 2_000, Trade.EXTERNAL, 0.13),
    Rate("EXT.GAT", "Fabricated MS / CNC laser-cut sliding main entrance gate", "nos", 42_000, Trade.EXTERNAL, 0.16),
    Rate("EXT.PAV", "Interlocking concrete paver driveway and garden footpath", "m2", 780, Trade.EXTERNAL, 0.12),
    Rate("EXT.LND", "Lawn turfing, topsoil dressing and garden soft landscaping", "m2", 420, Trade.EXTERNAL, 0.20),
    Rate("EXT.POL", "RCC swimming pool shell, waterproofing, glass mosaic tiling & filtration", "m2", 32_000, Trade.EXTERNAL, 0.18),
    Rate("RLG.SS", "SS 304 and toughened glass railing to balconies & staircase", "m", 4_100, Trade.EXTERNAL, 0.15),
    Rate("RLG.MS", "Powder-coated MS balustrade railing to balconies & staircase", "m", 2_000, Trade.EXTERNAL, 0.13),
    # -------------------------------------------------------- preliminaries --
    Rate("PRE.SIT", "Site mobilisation, temporary shed, curing water & construction power", "ls", 60_000, Trade.PRELIMINARIES, 0.18),
    Rate("PRE.SCF", "External MS tubular scaffolding and safety netting", "m2", 125, Trade.PRELIMINARIES, 0.14),
    Rate("PRE.CLN", "Debris carting and deep handover cleaning", "m2", 70, Trade.PRELIMINARIES, 0.14),
)


@dataclass(slots=True)
class RateSchedule:
    """A priced schedule, regionally adjusted and specification-adjusted."""

    region: str = "IN-TN"
    currency: str = "INR"
    finish_tier: FinishTier = FinishTier.STANDARD
    rates: dict[str, Rate] = field(default_factory=dict)
    #: Applied on top of the regional index, e.g. for market escalation.
    escalation: float = 1.0
    source: str = "AIP indicative schedule, CPWD DSR conventions"

    def __post_init__(self) -> None:
        if not self.rates:
            self.rates = {rate.code: rate for rate in BASE_RATES}

    def factor_for(self, trade: Trade) -> float:
        """Total multiplier applied to a trade's base rate."""
        factor = region_multiplier(self.region) * self.escalation
        if trade in FINISH_SENSITIVE:
            factor *= self.finish_tier.multiplier
        return factor

    def rate_for(self, code: str) -> Rate | None:
        return self.rates.get(code)

    def price(self, code: str, quantity: float) -> tuple[float, Rate | None]:
        rate = self.rates.get(code)
        if rate is None:
            return 0.0, None
        return quantity * rate.rate * self.factor_for(rate.trade), rate

    def to_dict(self) -> dict[str, Any]:
        return {
            "region": self.region,
            "currency": self.currency,
            "finish_tier": self.finish_tier.value,
            "escalation": self.escalation,
            "source": self.source,
            "region_multiplier": region_multiplier(self.region),
            "rates": [
                {
                    "code": r.code,
                    "description": r.description,
                    "unit": r.unit,
                    "base_rate": r.rate,
                    "applied_rate": round(r.rate * self.factor_for(r.trade), 2),
                    "trade": r.trade.value,
                    "volatility": r.volatility,
                }
                for r in self.rates.values()
            ],
        }

    @classmethod
    def from_file(cls, path: str | Path) -> RateSchedule:
        """Load a firm's own tendered rates, overriding the indicative schedule."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        rates = {rate.code: rate for rate in BASE_RATES}
        for item in data.get("rates", []):
            code = item["code"]
            existing = rates.get(code)
            rates[code] = Rate(
                code=code,
                description=item.get("description", existing.description if existing else code),
                unit=item.get("unit", existing.unit if existing else "nos"),
                rate=float(item["rate"]),
                trade=Trade(item.get("trade", existing.trade.value if existing else "preliminaries")),
                volatility=float(item.get("volatility", existing.volatility if existing else 0.12)),
                notes=item.get("notes", ""),
            )
        return cls(
            region=data.get("region", "IN-TN"),
            currency=data.get("currency", "INR"),
            finish_tier=FinishTier(data.get("finish_tier", "standard")),
            rates=rates,
            escalation=float(data.get("escalation", 1.0)),
            source=data.get("source", "firm-supplied schedule"),
        )


def default_schedule(
    region: str = "IN-TN", finish_tier: FinishTier = FinishTier.STANDARD
) -> RateSchedule:
    return RateSchedule(region=region, finish_tier=finish_tier)


#: Flooring specification by room type and tier - drives which rate code applies.
FLOOR_FINISH_CODES: dict[str, dict[str, str]] = {
    "economy": {
        "wet": "FLR.CER", "living": "FLR.VIT", "bedroom": "FLR.VIT",
        "service": "FLR.IPS", "outdoor": "FLR.KOT", "default": "FLR.VIT",
    },
    "standard": {
        "wet": "FLR.CER", "living": "FLR.VIT", "bedroom": "FLR.VIT",
        "service": "FLR.KOT", "outdoor": "FLR.KOT", "default": "FLR.VIT",
    },
    "premium": {
        "wet": "FLR.CER", "living": "FLR.GRN", "bedroom": "FLR.WDN",
        "service": "FLR.KOT", "outdoor": "FLR.KOT", "default": "FLR.VIT",
    },
    "luxury": {
        "wet": "FLR.CER", "living": "FLR.MRB", "bedroom": "FLR.WDN",
        "service": "FLR.GRN", "outdoor": "FLR.GRN", "default": "FLR.GRN",
    },
}

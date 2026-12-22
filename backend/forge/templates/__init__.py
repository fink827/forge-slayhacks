from .base import Template
from .bearing_housing import BearingHousingTemplate
from .belt_drive import BeltDriveTemplate
from .bracket import BracketTemplate
from .coupler import ShaftCouplerTemplate
from .custom import CustomPartTemplate
from .enclosure import EnclosureTemplate
from .fastener import ThreadedFastenerTemplate
from .gear import SpurGearTemplate
from .gear_pair import GearPairTemplate
from .hinge import HingeTemplate
from .motor_mount import MotorMountAssemblyTemplate
from .plate import MountingPlateTemplate
from .pulley import TimingPulleyTemplate
from .sheet_metal import SheetMetalBracketTemplate
from .snap_fit import SnapFitTemplate
from .standoff import StandoffTemplate
from .wheel import WheelTemplate

TEMPLATES: dict[str, Template] = {
    t.id: t
    for t in (WheelTemplate(), BracketTemplate(), EnclosureTemplate(), SpurGearTemplate(),
              ShaftCouplerTemplate(), MountingPlateTemplate(), GearPairTemplate(), TimingPulleyTemplate(), BeltDriveTemplate(),
              BearingHousingTemplate(), ThreadedFastenerTemplate(), MotorMountAssemblyTemplate(), SheetMetalBracketTemplate(), SnapFitTemplate(),
              HingeTemplate(), StandoffTemplate(), CustomPartTemplate())
}


def get_template(tid: str) -> Template:
    if tid not in TEMPLATES:
        raise KeyError(f"Unknown template '{tid}'. Supported: {', '.join(TEMPLATES)}")
    return TEMPLATES[tid]

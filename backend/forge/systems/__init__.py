"""FORGE Systems: several parts as one design.

A `SystemSpec` (spec.py) names parts (a template with parameters, or a purchased item from
library/), links between their parameters (graph.py), and mates between their interfaces
(interfaces.py, place.py). `build.build_system` resolves, builds, places and measures it. Nothing
here changes how a single-part `DesignSpec` behaves.
"""

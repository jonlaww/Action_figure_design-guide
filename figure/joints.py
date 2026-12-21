"""Parametric joint library, fit-based selection and compliance screens.

Pure Python, no dependencies. Every number here is a nominal design value.
None has been qualified by a print. Use the fit coupons before trusting one.
"""

from dataclasses import dataclass
import math

BEND, SIDE, TWIST = "bend", "side", "twist"

# Screening strain limits for repeated flexing. Deliberately below yield.
# Experimental values, unvalidated for any specific filament or orientation.
STRAIN_LIMIT = {"PLA": 0.01, "PETG": 0.02, "PP": 0.05, "TPU": 0.20}


@dataclass(frozen=True)
class Joint:
    key: str
    label: str
    motions: frozenset  # subset of {BEND, SIDE, TWIST}
    sizes: tuple  # nominal size in mm: ball, pin or peg diameter, flexure thickness
    swing_deg: float  # nominal usable swing each side of neutral
    wall_mm: float  # material kept around the moving element
    clearance_mm: float  # diametral
    envelope_extra_mm: float = 0.0  # stacked features such as a clevis
    holds_pose: bool = True
    compliant: bool = False
    extra_parts: int = 0  # separate pieces beyond the two limbs
    flexure_length_mm: float = 0.0
    note: str = ""

    def envelope(self, size):
        """Smallest limb diameter in mm that can contain this joint."""
        if self.compliant:
            return max(2.0, size + 2 * self.wall_mm)
        return size + self.clearance_mm + 2 * self.wall_mm + self.envelope_extra_mm

    def swing(self, size, material="PETG"):
        if not self.compliant:
            return self.swing_deg
        return flexure_max_angle(size, self.flexure_length_mm, STRAIN_LIMIT[material])


LIBRARY = (
    Joint(
        "ball",
        "Ball and split socket",
        frozenset({BEND, SIDE, TWIST}),
        (4, 6, 8, 10),
        40,
        1.6,
        0.10,
        note="Existing coupon family. Swing is limited by the socket lip.",
    ),
    Joint(
        "barbell",
        "Double ball link",
        frozenset({BEND, SIDE, TWIST}),
        (4, 6),
        70,
        1.6,
        0.10,
        extra_parts=1,
        note="Two sockets share the swing. Needs a link about 2.5 ball diameters long.",
    ),
    Joint(
        "swivel_hinge",
        "Swivel peg with hinge",
        frozenset({BEND, SIDE}),
        (2, 3),
        135,
        1.2,
        0.20,
        envelope_extra_mm=2.4,
        note="Two crossed axes. Size is the hinge pin.",
    ),
    Joint(
        "double_hinge",
        "Double pin hinge",
        frozenset({BEND}),
        (2, 3),
        150,
        1.2,
        0.20,
        extra_parts=1,
        note="Existing elbow and knee design. Needs a separate link part.",
    ),
    Joint(
        "hinge",
        "Single pin hinge",
        frozenset({BEND}),
        (1.75, 2, 3),
        135,
        1.2,
        0.20,
        note="1.75 mm accepts a filament offcut as the pin.",
    ),
    Joint(
        "swivel",
        "Swivel peg",
        frozenset({TWIST}),
        (3, 4, 5),
        180,
        1.2,
        0.20,
        note="Rotation about the limb axis only.",
    ),
    Joint(
        "flexure",
        "Living hinge",
        frozenset({BEND}),
        (0.4, 0.6, 0.8),
        0,
        0.8,
        0,
        holds_pose=False,
        compliant=True,
        flexure_length_mm=4.0,
        note="Springs back to neutral. Print with layers running along the bend.",
    ),
)


@dataclass(frozen=True)
class Role:
    needs: frozenset
    target_deg: float  # swing wanted each side of neutral. 0 means not assessed
    prefer: str = BEND  # motion to keep when a joint cannot cover them all


ROLES = {
    "shoulder": Role(frozenset({BEND, SIDE}), 90),
    "elbow": Role(frozenset({BEND}), 135),
    "wrist": Role(frozenset({TWIST}), 0, TWIST),
    "hip": Role(frozenset({BEND, SIDE}), 60),
    "knee": Role(frozenset({BEND}), 135),
    "ankle": Role(frozenset({BEND, SIDE}), 30),
    "neck": Role(frozenset({BEND, SIDE, TWIST}), 30, TWIST),
    "head": Role(frozenset({BEND, SIDE, TWIST}), 30, TWIST),
    "waist": Role(frozenset({TWIST}), 0, TWIST),
    "finger": Role(frozenset({BEND}), 60),
}


@dataclass(frozen=True)
class Choice:
    status: str  # OK, LIMITED or FUSED
    joint: str
    size_mm: float
    envelope_mm: float
    swing_deg: float
    reason: str


def _rank(joint, size, role, target, material):
    swing = joint.swing(size, material)
    full = role.needs <= joint.motions
    reach = swing >= target
    ok = full and reach and joint.holds_pose
    covered = len(role.needs & joint.motions)
    # Best first: fully OK, pose-holding, motions covered, the preferred motion,
    # reach, fewest parts, size, least surplus motion.
    return (
        ok,
        joint.holds_pose,
        covered,
        role.prefer in joint.motions,
        min(swing, target) if target else 1,
        -joint.extra_parts,
        size,
        -len(joint.motions - role.needs),  # then no more mechanism than needed
    )


def select(role_name, diameter_mm, target_deg=None, material="PETG", library=LIBRARY):
    """Pick the best joint that fits inside a limb of the given diameter.

    target_deg overrides the role default, for example from a rig limit.
    """
    role = ROLES[role_name]
    target = role.target_deg if target_deg is None else target_deg
    best = None
    for joint in library:
        if not role.needs & joint.motions:
            continue
        for size in joint.sizes:
            if joint.envelope(size) > diameter_mm:
                continue
            key = _rank(joint, size, role, target, material)
            if best is None or key > best[0]:
                best = (key, joint, size)
    if best is None:
        return Choice(
            "FUSED", "none", 0, 0, 0, f"No joint fits inside {diameter_mm:.1f} mm"
        )
    ok, joint, size = best[0][0], best[1], best[2]
    holds, full = joint.holds_pose, role.needs <= joint.motions
    swing = joint.swing(size, material)
    why = []
    if not full:
        why.append("missing " + "/".join(sorted(role.needs - joint.motions)))
    if swing < target:
        why.append(f"swing {swing:.0f} of {target:.0f} deg")
    if not holds:
        why.append("springs back, does not hold a pose")
    return Choice(
        "OK" if ok else "LIMITED",
        joint.key,
        size,
        round(joint.envelope(size), 2),
        round(swing, 1),
        "; ".join(why),
    )


def required_diameter(role_name, target_deg=None, material="PETG", library=LIBRARY):
    """Smallest limb diameter at which this role gets an OK joint, or None."""
    role = ROLES[role_name]
    target = role.target_deg if target_deg is None else target_deg
    fits = [
        j.envelope(s)
        for j in library
        for s in j.sizes
        if _rank(j, s, role, target, material)[0]
    ]
    return min(fits) if fits else None


# Compliance screens. Small-deflection beam theory, pseudo-rigid-body model.


def flexure_strain(thickness_mm, length_mm, angle_deg):
    """Peak bending strain of a uniform strip bent through angle over length."""
    return thickness_mm * math.radians(angle_deg) / (2 * length_mm)


def flexure_max_angle(thickness_mm, length_mm, strain_limit):
    """Largest bend in degrees that stays under the strain limit."""
    return math.degrees(2 * length_mm * strain_limit / thickness_mm)


def flexure_return_torque(modulus_mpa, width_mm, thickness_mm, length_mm, angle_deg):
    """Spring-back torque in N mm, treating the strip as a pivot with K = EI/L."""
    inertia = width_mm * thickness_mm**3 / 12
    return modulus_mpa * inertia / length_mm * math.radians(angle_deg)


def gravity_torque(masses_g_and_levers_mm):
    """N mm about a joint from (mass in g, horizontal distance in mm) pairs."""
    return sum(m / 1000 * 9.81 * d for m, d in masses_g_and_levers_mm)


def holds(breakaway_nmm, gravity_nmm, return_nmm=0.0, margin=1.5):
    """True when measured breakaway torque covers gravity plus spring-back."""
    return breakaway_nmm >= margin * (gravity_nmm + return_nmm)

"""Certified native linear supply-pipe search with conservative fallback."""

from dataclasses import replace
from math import exp

from scipy.optimize import brentq

from enersyslab.solar_operating_point import NativeCollector


def improved_operating_point(circuit, inputs):
    """Use an exact single-peak proof only for lossless return, linear source.

    With z=1/(m*cp), d=Tr-Ta>=0, Q>0 and supply UA=U>0:
    Td-Ta=min(d+Q*z,Tmax-Ta)*exp(-U*z).
    The free branch derivative changes sign once at z=1/U-d/Q;
    the capped branch decreases. The peak is the smaller positive free
    maximum and cap intersection. General quadratic/return-loss/IAM/custom
    cases retain the existing sample/peak/Brent fallback.
    """
    i = inputs
    back, pipe, collector = (
        circuit.return_pipe,
        circuit.supply_pipe,
        circuit.collector,
    )
    native = isinstance(collector, NativeCollector)
    certified = (
        native
        and "eta_0" not in collector.parameters
        and (back is None or back.length_m * back.linear_loss_w_per_m_k == 0)
        and pipe is not None
        and i.return_temperature_k >= pipe.ambient_temperature_k
        and i.maximum_temperature_k > i.return_temperature_k
    )
    if not certified:
        return circuit.solve(i)
    p = collector.parameters
    q = p["aperture_area_m2"] * max(
        0.0,
        p["optical_efficiency"] * i.irradiance_w_per_m2
        - p["loss_w_per_m2_k"]
        * (i.return_temperature_k - i.ambient_temperature_k),
    )
    u = pipe.length_m * pipe.linear_loss_w_per_m_k
    if q <= 0 or u == 0:
        return circuit.solve(i)
    cp = i.specific_heat_j_per_kg_k
    lo, hi = i.minimum_mass_flow_kg_per_s, i.maximum_mass_flow_kg_per_s
    d = i.return_temperature_k - pipe.ambient_temperature_k
    peak_z = min(
        max(0.0, 1 / u - d / q),
        (i.maximum_temperature_k - i.return_temperature_k) / q,
    )
    peak = hi if peak_z == 0 else min(hi, max(lo, 1 / (cp * peak_z)))

    def temperature(m):
        z = 1 / (m * cp)
        return pipe.ambient_temperature_k + min(
            d + q * z, i.maximum_temperature_k - pipe.ambient_temperature_k
        ) * exp(-u * z)

    if temperature(hi) >= i.required_temperature_k:
        mass = hi
    elif temperature(peak) < i.required_temperature_k + 1e-10:
        # Preserve full diagnostics and strict physical checks, also on a
        # near-tangent peak where the temperature reserve exceeds feasibility.
        return circuit.solve(i)
    else:
        mass = brentq(
            lambda m: temperature(m) - i.required_temperature_k - 1e-10,
            peak,
            hi,
            xtol=1e-13,
            rtol=1e-12,
        )
    point = circuit.solve(
        replace(
            i,
            minimum_mass_flow_kg_per_s=mass,
            maximum_mass_flow_kg_per_s=mass,
        )
    )
    return replace(
        point,
        diagnostics=replace(
            point.diagnostics,
            method="certified_linear_supply",
            search_scope="proved_single_peak",
        ),
    )


def native_piped_operating_point(circuit, inputs):
    """Strictly concave target-feasibility residual in reciprocal flow.

    This is a feasibility maximum, not a claim about a unimodal outlet curve.
    Equal collector/pipe ambient, Tr>=Ta, Treq>Tr, nonnegative coefficients
    and native mean-fluid quadratic physics are required. See the interface
    document for the convexity proof, cap bound and fallback limitations.
    """
    from math import expm1, log

    from scipy.optimize import minimize_scalar

    from enersyslab.models import collector_effective_irradiance

    i = inputs
    c = circuit.collector
    pipes = (circuit.supply_pipe, circuit.return_pipe)
    certified = (
        isinstance(c, NativeCollector)
        and "eta_0" in c.parameters
        and c.parameters.get("iam_b0") is None
        and i.required_temperature_k
        > i.return_temperature_k
        >= i.ambient_temperature_k
        and i.maximum_temperature_k > i.required_temperature_k
        and all(
            p is None or p.ambient_temperature_k == i.ambient_temperature_k
            for p in pipes
        )
        and min(
            c.parameters[k]
            for k in ("eta_0", "a1_w_per_m2_k", "a2_w_per_m2_k2")
        )
        >= 0
    )
    if not certified:
        return improved_operating_point(circuit, i)
    cp = i.specific_heat_j_per_kg_k
    lo = 1 / (i.maximum_mass_flow_kg_per_s * cp)
    hi = 1 / (i.minimum_mass_flow_kg_per_s * cp)
    us, ur = (p.length_m * p.linear_loss_w_per_m_k if p else 0 for p in pipes)
    d = i.return_temperature_k - i.ambient_temperature_k
    r = i.required_temperature_k - i.ambient_temperature_k
    if us > 0:
        hi = min(
            hi,
            log((i.maximum_temperature_k - i.ambient_temperature_k) / r) / us,
        )
    p = c.parameters
    effective = collector_effective_irradiance(p, i.irradiance_w_per_m2)
    calls = iterations = 0

    def residual(z):
        nonlocal calls
        calls += 1
        inlet = d * exp(-ur * z)
        outlet = r * exp(us * z)
        mean = (inlet + outlet) / 2
        # Stable form of (outlet-inlet)/z, also for very small z.
        lift_power = (r - d + r * expm1(us * z) - d * expm1(-ur * z)) / z
        return (
            p["reference_area_m2"]
            * (
                p["eta_0"] * effective
                - p["a1_w_per_m2_k"] * mean
                - p["a2_w_per_m2_k2"] * mean**2
            )
            - lift_power
        )

    if hi < lo:
        mass = 0.0
    elif residual(lo) >= 1e-6:
        mass = i.maximum_mass_flow_kg_per_s
    else:
        maximum = (
            minimize_scalar(
                lambda z: -residual(z),
                bounds=(lo, hi),
                method="bounded",
                options={"xatol": 1e-16, "maxiter": 100},
            )
            if lo < hi
            else None
        )
        candidates = [lo, hi] + ([float(maximum.x)] if maximum else [])
        peak = max(candidates, key=residual)
        if residual(peak) < 1e-6:
            # Tangency/near-zero feasibility: retain the conservative checked
            # fallback, rather than misclassifying numerical noise as proof.
            if residual(peak) > -1e-6:
                return circuit.solve(i)
            mass = 0.0
        else:
            # 1e-6 W reserve, with final native physical verification below.
            root, info = brentq(
                lambda z: residual(z) - 1e-6,
                lo,
                peak,
                xtol=1e-16,
                rtol=1e-12,
                full_output=True,
            )
            iterations = info.iterations
            mass = min(i.maximum_mass_flow_kg_per_s, 1 / (cp * root))
    # Verify the original physical model, preserving its energy/admission API.
    checked = circuit.solve(
        replace(
            i,
            minimum_mass_flow_kg_per_s=mass or i.maximum_mass_flow_kg_per_s,
            maximum_mass_flow_kg_per_s=mass or i.maximum_mass_flow_kg_per_s,
        )
    )
    if mass and not checked.feasible:
        return circuit.solve(i)
    if not mass and checked.feasible:
        return circuit.solve(i)
    return replace(
        checked,
        diagnostics=replace(
            checked.diagnostics,
            method="concave_native_target",
            root_iterations=iterations,
            scalar_residual_evaluations=calls,
            search_scope="proved_concave_target_residual",
        ),
    )

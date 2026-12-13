"""Shared existing TES-1D geometry and loss construction, without PathSim."""

import numpy as np
from thermal_energy_storage_model import (
    ConstantAmbientLoss,
    CylinderGeometry,
    LossModel,
    StorageConfig,
    ThermalStorage1D,
    TruncatedPyramidGeometry,
)

from enersyslab.adapters.tes_ground import PitGroundLoss


class SurfaceAmbientLoss(LossModel):
    """Separate lid, side and floor U-values against one ambient boundary.

    TES-1D includes lid/floor in the boundary cells' wall areas. Correct only
    those cap contributions, preserving the lateral area of both end cells.
    Positive heat flow follows TES-1D's convention: into the water.
    """

    air_temperature_attr = "T_ambient"

    def __init__(self, parameters, geometry, ambient_deg_c):
        self.T_ambient = ambient_deg_c
        self.u_side = parameters["u_side_w_per_m2_k"]
        self.lid_ua_correction = (
            parameters["u_lid_w_per_m2_k"] - self.u_side
        ) * geometry.A_cross(geometry.height)
        self.floor_ua_correction = (
            parameters["u_floor_w_per_m2_k"] - self.u_side
        ) * geometry.A_cross(0.0)

    def Q_loss_nodes(self, T_nodes, A_wall_nodes, z_node_centers):
        del z_node_centers
        conductance = self.u_side * A_wall_nodes.copy()
        conductance[0] += self.lid_ua_correction
        conductance[-1] += self.floor_ua_correction
        return conductance * (self.T_ambient - T_nodes)


def create_storage(
    p,
    water,
    initial,
    ambient,
    *,
    ground_temperature=None,
    ground_temperatures=None,
    far_ground_temperature=None,
    solver="explicit",
):
    """Construct the shared TES geometry/loss model without runtime policy."""
    if p.get("geometry", "cylinder") == "truncated_pyramid":
        geometry = TruncatedPyramidGeometry(
            a_top=p["top_side_length_m"],
            b_top=p["top_side_length_m"],
            a_bottom=p["bottom_side_length_m"],
            b_bottom=p["bottom_side_length_m"],
            height=p["height_m"],
        )
    else:
        geometry = CylinderGeometry.from_volume(p["volume_m3"], p["height_m"])
    node_volumes = geometry.V_nodes(p["layers"])
    if p["loss_model"] == "surface_ambient":
        loss = SurfaceAmbientLoss(p, geometry, ambient - 273.15)
    elif p["loss_model"] == "transient_ground":
        ground_initial = (
            ground_temperatures
            if ground_temperatures is not None
            else ground_temperature
        )
        loss = PitGroundLoss(
            p,
            geometry,
            ambient - 273.15,
            np.asarray(ground_initial) - 273.15,
            far_ground_temperature - 273.15,
        )
    else:
        loss = ConstantAmbientLoss(
            p["ua_w_per_k"] / float(sum(geometry.A_wall_nodes(p["layers"]))),
            ambient - 273.15,
        )
    config = StorageConfig(
        solver=solver,
        volume=p["volume_m3"],
        height=p["height_m"],
        geometry=geometry,
        n_nodes=p["layers"],
        rho=water.density_kg_per_m3,
        cp=water.specific_heat_j_per_kg_k,
        lambda_fluid=p["effective_conductivity_w_per_m_k"],
        lambda_eff_factor=1.0,
        advection_scheme=p["advection_scheme"],
        loss_model=loss,
    )
    model = ThermalStorage1D(config)
    state = model.initialize(np.array(initial) - 273.15)
    return model, state, node_volumes

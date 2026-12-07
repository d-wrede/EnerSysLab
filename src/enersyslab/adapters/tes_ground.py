"""TES-1D ground chains for every wetted side segment, with a separate lid."""

import numpy as np
from thermal_energy_storage_model import TransientGroundLoss


class PitGroundLoss(TransientGroundLoss):
    """Adapt the library RC ground model to separate caps and cell faces.

    State rows are an unused lid row followed by one chain per water layer.
    The last state column accumulates lid loss / far-field loss in J/m²;
    preceding columns contain ground temperatures in degrees Celsius.

    Boundary resistances are half-cell resistances, so thickness_m measures
    wall-to-far-field distance, with temperatures at soil cell centres.
    One explicit RC update per TES substep preserves the exchanged energy;
    scenario validation bounds PathSim's maximum interval for positivity.
    Optionally the top side strip joins the lid at the same U against air.
    Its ground state row remains inactive, retaining the regular state shape.
    No extra wall insulation, groundwater flow or lateral soil coupling is
    implied by this independent, surface-normal 1D chain approximation.
    """

    air_temperature_attr = "T_ambient_lid"

    def __init__(self, parameters, geometry, ambient, initial, far):
        g = parameters["ground"]
        self.lid_area = geometry.A_cross(geometry.height)
        self.ground_areas = geometry.A_wall_nodes(parameters["layers"])
        self.ground_areas[0] -= self.lid_area
        self.upper_side_air = parameters.get("upper_side_boundary") == "air"
        self.air_area = self.lid_area
        if self.upper_side_air:
            self.air_area += self.ground_areas[0]
            self.ground_areas[0] = 0.0
        super().__init__(
            U_lid=parameters["u_lid_w_per_m2_k"],
            T_ambient_lid=ambient,
            lambda_soil=g["conductivity_w_per_m_k"],
            rho_soil=g["density_kg_per_m3"],
            cp_soil=g["specific_heat_j_per_kg_k"],
            d_total=g["thickness_m"],
            n_layers=g["layers"],
            T_far=far,
            T_init=far,
        )
        self.initial_temperatures = np.broadcast_to(
            np.asarray(initial), (parameters["layers"], self.n_layers)
        ).copy()
        self.max_dt = self._R * self._C / (4 if self.n_layers == 1 else 3)

    def initial_state(self, n_nodes):
        field = super().initial_state(n_nodes + 1)
        field[1:] = self.initial_temperatures
        return np.column_stack((field, np.zeros(n_nodes + 1)))

    def _field(self, state, n_nodes):
        if state is None:
            return self.initial_state(n_nodes)
        if state.shape != (n_nodes + 1, self.n_layers + 1):
            raise ValueError("Invalid pit ground state shape")
        return state

    def _fluxes(self, temperatures, ground):
        """W/m², positive from water towards the far boundary."""
        flux = np.empty((len(temperatures), self.n_layers + 1))
        flux[:, 0] = 2 * (temperatures - ground[:, 0]) / self._R
        flux[:, 1:-1] = (ground[:, :-1] - ground[:, 1:]) / self._R
        flux[:, -1] = 2 * (ground[:, -1] - self.T_far) / self._R
        return flux

    def Q_loss_nodes(self, T_nodes, A_wall_nodes, z_node_centers, state=None):
        del A_wall_nodes, z_node_centers
        field = self._field(state, len(T_nodes))
        flux = self._fluxes(T_nodes, field[1:, :-1])
        water_heat = -self.ground_areas * flux[:, 0]
        water_heat[0] += (
            self.U_lid * self.air_area * (self.T_ambient_lid - T_nodes[0])
        )
        return water_heat

    def advance(self, T_nodes, A_wall_nodes, z_node_centers, dt, state=None):
        del A_wall_nodes, z_node_centers
        if dt > self.max_dt:
            raise ValueError("Time step exceeds the ground RC stability limit")
        field = self._field(state, len(T_nodes))
        flux = self._fluxes(T_nodes, field[1:, :-1])
        candidate = field.copy()
        candidate[1:, :-1] += dt / self._C * (flux[:, :-1] - flux[:, 1:])
        candidate[0, -1] += dt * self.U_lid * (T_nodes[0] - self.T_ambient_lid)
        candidate[1:, -1] += dt * flux[:, -1]
        if self.upper_side_air:
            candidate[1] = field[1]
        return candidate

    def observations(self, state, total_loss):
        ground = state[1:, :-1]
        stored = float(
            np.sum(
                (ground - self.initial_temperatures)
                * self._C
                * self.ground_areas[:, None]
            )
        )
        air = float(state[0, -1] * self.air_area)
        far = float(np.dot(state[1:, -1], self.ground_areas))
        return [
            air,
            total_loss - air,
            stored,
            far,
            *(ground[:, 0] + 273.15),
            *(ground.ravel() + 273.15),
        ]

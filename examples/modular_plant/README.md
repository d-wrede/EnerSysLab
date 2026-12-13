# Shared modular plant

A small 60 s synthetic plant combines the existing solar/two-store circuit
(including transient ground) and the existing two-boiler/substation circuit.
They share one component namespace, one PathSim simulation and one transactional
acceptance barrier. The circuits have separate physical return paths; this
fixture does not implement storage preheating of the boiler network.

```sh
uv run --locked --extra tes-1d enersyslab validate-modular examples/modular_plant/scenario.yaml
uv run --locked --extra tes-1d enersyslab simulate-modular examples/modular_plant/scenario.yaml --output /tmp/modular-plant
```

The plant declares physical components, layouts and numerical groups; controls
assign their actuators; the scenario owns forcing, duration and initial states.
`modular_configuration.json` is revalidatable canonical SI configuration.
`modular_result.json` contains SI results nested under `assemblies.solar` and
`assemblies.supply`, including independent storage and boiler energy balances.
See [the integration contract](../../docs/modular_plant_interfaces.md).

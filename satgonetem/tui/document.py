"""A YAML draft associated with its original scenario path."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from satgonetem.experiment import ExperimentRunner, Scenario, default_scenario
from satgonetem.telemetry.writers import write_text_atomic


@dataclass
class ScenarioDocument:
    path: Path
    saved_text: str | None = None

    @classmethod
    def open(cls, path: Path) -> ScenarioDocument:
        path = path.resolve()
        return cls(path, path.read_text(encoding="utf-8"))

    @classmethod
    def new(cls, path: Path) -> tuple[ScenarioDocument, str]:
        path = path.resolve()
        if path.exists():
            raise FileExistsError(f"{path} already exists. Use /open to edit it.")
        starter = default_scenario(path.stem)
        return cls(path), yaml.safe_dump(starter.to_dict(), sort_keys=False)

    def validate(self, text: str) -> Scenario:
        scenario = Scenario.from_yaml(text, self.path)
        ExperimentRunner(scenario).validate()
        return scenario

    def _check_disk(self) -> None:
        try:
            current = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = None
        if current != self.saved_text:
            raise RuntimeError(f"{self.path} changed on disk. Reload it with /discard.")

    def save(self, text: str) -> Scenario:
        scenario = self.validate(text)
        self._check_disk()
        write_text_atomic(self.path, text)
        self.saved_text = text
        return scenario

    def require_saved(self, text: str) -> None:
        if text != self.saved_text:
            raise ValueError("Save the scenario before running it.")
        self._check_disk()


def summarize(scenario: Scenario) -> str:
    if scenario.topology:
        topology = f"Topology  {scenario.topology}"
    else:
        stations = ", ".join(station.name for station in scenario.ground_stations)
        shells = ", ".join(
            f"{shell.identifier} ({shell.planes} × {shell.satellites_per_plane})"
            for shell in scenario.shells
        )
        topology = f"Shells  {shells}\nGround stations  {stations or 'None'}"
    link_fields = (
        "isl_link_capacity",
        "gnd_link_capacity",
        "ground_object_link_capacity",
        "link_loss_percent",
        "link_jitter_ms",
        "link_netem_limit",
        "link_txqueuelen",
    )
    link = ", ".join(
        f"{field}={scenario.network[field]}"
        for field in link_fields
        if field in scenario.network
    )
    network = ", ".join(
        f"{field}={value}"
        for field, value in scenario.network.items()
        if field not in link_fields
    )
    return "\n".join(
        (
            topology,
            f"Link properties  {link or 'Inherited settings'}",
            f"Network overrides  {network or 'None'}",
            f"Routing  {scenario.routing or 'Disabled'}",
            f"Duration  {scenario.duration_s:g} s  ·  Tick  {scenario.tick_s} s",
            f"Traffic  {len(scenario.traffic)}  ·  Events  {len(scenario.events)}",
        )
    )

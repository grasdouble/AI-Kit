"""Shared orchestration, profile persistence, and session handling for Workers."""

from importlib import import_module


PROVIDERS = {"omp": "workers.omp", "claude-cli": "workers.claude", "copilot-cli": "workers.copilot"}


def provider(cli):
    return import_module(f"..{PROVIDERS[cli]}", __package__)

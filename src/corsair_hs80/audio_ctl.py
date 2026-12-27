"""Controle seguro de volume e mute pelo WirePlumber (wpctl)."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

DEFAULT_SINK = "@DEFAULT_AUDIO_SINK@"
COMMAND_TIMEOUT_SECONDS = 2.0
_VOLUME_PATTERN = re.compile(r"\bVolume:\s*([0-9]+(?:\.[0-9]+)?)")


@dataclass(frozen=True, slots=True)
class AudioState:
    """Estado legivel do sink padrao; valores None indicam indisponibilidade."""

    available: bool
    volume: float | None = None
    muted: bool | None = None
    error: str | None = None


def _run_wpctl(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["wpctl", *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=COMMAND_TIMEOUT_SECONDS,
    )


def get_audio_state() -> AudioState:
    """Le volume/mute do sink padrao, retornando estado indisponivel sem sink."""
    try:
        result = _run_wpctl("get-volume", DEFAULT_SINK)
    except (OSError, subprocess.TimeoutExpired) as error:
        return AudioState(available=False, error=str(error))

    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "wpctl falhou"
        return AudioState(available=False, error=detail)

    match = _VOLUME_PATTERN.search(result.stdout)
    if match is None:
        return AudioState(available=False, error="Resposta de volume do wpctl invalida")

    return AudioState(
        available=True,
        volume=float(match.group(1)),
        muted="[MUTED]" in result.stdout.upper(),
    )


def set_volume(volume: float) -> AudioState:
    """Define volume entre 0.0 e 1.0; nao tenta alterar sinks inexistentes."""
    if not 0.0 <= volume <= 1.0:
        raise ValueError("volume deve estar entre 0.0 e 1.0")
    try:
        result = _run_wpctl("set-volume", DEFAULT_SINK, f"{volume:.2f}")
    except (OSError, subprocess.TimeoutExpired) as error:
        return AudioState(available=False, error=str(error))
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "wpctl falhou"
        return AudioState(available=False, error=detail)
    return get_audio_state()


def set_muted(muted: bool) -> AudioState:
    """Define mute no sink padrao; um sink ausente resulta em erro visivel."""
    try:
        result = _run_wpctl("set-mute", DEFAULT_SINK, "1" if muted else "0")
    except (OSError, subprocess.TimeoutExpired) as error:
        return AudioState(available=False, error=str(error))
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "wpctl falhou"
        return AudioState(available=False, error=detail)
    return get_audio_state()


def toggle_mute() -> AudioState:
    """Inverte mute somente quando ha um estado de sink disponivel."""
    state = get_audio_state()
    if not state.available or state.muted is None:
        return state
    return set_muted(not state.muted)

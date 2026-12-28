"""Painel GTK3 para status do Corsair HS80 e controles de audio."""

from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path
from typing import Any

from .audio_ctl import AudioState, get_audio_state, set_volume, toggle_mute
from .telemetry import (
    Telemetry,
    collect_telemetry,
    compute_battery_label,
    load_telemetry,
    _preserve_cached_battery,
    save_telemetry,
)

LOGGER = logging.getLogger(__name__)
POLL_INTERVAL_MS = 5_000
VOLUME_DEBOUNCE_MS = 250
EASYEFFECTS_PRESETS = Path.home() / ".config/easyeffects/output"

_STATUS_LABELS = {
    "wireless": "WIRELESS",
    "usb": "USB",
    "offline": "OFFLINE",
}

_DASHBOARD_CSS = b"""
window {
    background-color: #121417;
    color: #e7e9ed;
}
label {
    color: #e7e9ed;
}
.dashboard-card {
    background-color: #1a1d22;
    border: 1px solid #2a2f37;
    border-radius: 12px;
    padding: 18px;
}
.dashboard-title {
    font-size: 22px;
    font-weight: 700;
}
.dashboard-subtitle, .dashboard-muted {
    color: #a0a6b0;
}
.dashboard-accent {
    color: #f5c400;
    font-weight: 700;
}
.dashboard-battery-charging {
    color: #f5c400;
    font-weight: 700;
}
.dashboard-battery-charged {
    color: #74d8a4;
    font-weight: 700;
}
.dashboard-battery-critical {
    color: #f08a9a;
    font-weight: 700;
}
.dashboard-badge {
    border-radius: 10px;
    padding: 6px 10px;
    font-size: 11px;
    font-weight: 700;
}
.badge-wireless {
    background-color: #3a3212;
    color: #f5c400;
}
.badge-usb {
    background-color: #18352d;
    color: #74d8a4;
}
.badge-offline {
    background-color: #35252a;
    color: #f08a9a;
}
button {
    background-color: #2a2f37;
    border: 1px solid #3a414c;
    border-radius: 7px;
    color: #f1f2f4;
    padding: 7px 12px;
}
button:hover {
    border-color: #f5c400;
}
scale highlight {
    background-color: #f5c400;
}
scale trough {
    background-color: #2a2f37;
}
"""


def _load_gtk() -> tuple[Any, Any, Any]:
    """Carrega GTK3 e GDK sem exigir componentes KDE."""
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    return Gtk, GLib, Gdk


def _status_label(status: str) -> str:
    """Converte o estado interno no texto curto usado pelo badge."""
    return _STATUS_LABELS.get(status, "OFFLINE")


def _badge_class(status: str) -> str:
    """Retorna a classe CSS correspondente ao status conhecido."""
    if status not in _STATUS_LABELS:
        status = "offline"
    return f"badge-{status}"


def _battery_text(state: Telemetry | None) -> str:
    """Apresenta a etiqueta calculada pelo estado confirmado de bateria."""
    battery_pct = state.battery_pct if state is not None else None
    charging = state.charging if state is not None else None
    return f"Bateria: {compute_battery_label(battery_pct, charging)}"


def _battery_class(state: Telemetry) -> str:
    """Escolhe destaque visual sem colorir uma leitura desconhecida."""
    if state.battery_pct is None:
        return "dashboard-muted"
    if state.battery_pct <= 10:
        return "dashboard-battery-critical"
    label = compute_battery_label(state.battery_pct, state.charging)
    if "Carregado" in label:
        return "dashboard-battery-charged"
    if "Carregando" in label:
        return "dashboard-battery-charging"
    return "dashboard-muted"


def _cache_text(state: Telemetry | None) -> str:
    """Mostra status e horario do ultimo JSON persistido."""
    if state is None:
        return "Último cache JSON (telemetry.json): ainda não disponível"
    return (
        f"Último cache JSON (telemetry.json): {_status_label(state.status)}"
        f" • {state.updated_at}"
    )


def _audio_text(state: AudioState | None) -> str:
    """Formata o estado do sink e explica quando o wpctl nao o encontrou."""
    if state is None:
        return "Consultando saída de áudio…"
    if not state.available:
        detail = f": {state.error}" if state.error else ""
        return f"Saída de áudio indisponível{detail}"
    volume = round((state.volume or 0.0) * 100)
    status = "mutado" if state.muted else "com áudio"
    return f"Volume: {volume}% • {status}"


def _preset_names() -> list[str]:
    """Lista presets de saida do EasyEffects sem falhar se a pasta nao existir."""
    try:
        return sorted(path.stem for path in EASYEFFECTS_PRESETS.glob("*.json"))
    except OSError as error:
        LOGGER.warning("Nao foi possivel listar perfis EasyEffects: %s", error)
        return []


def create_dashboard_window() -> Any:
    """Cria e apresenta a janela sem iniciar outro loop principal GTK."""
    Gtk, GLib, Gdk = _load_gtk()
    provider = Gtk.CssProvider()
    provider.load_from_data(_DASHBOARD_CSS)
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    window = Gtk.Window(title="Corsair HS80 RGB Wireless")
    window.set_default_size(700, 560)
    window.set_border_width(24)
    window.set_position(Gtk.WindowPosition.CENTER)

    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
    window.add(content)

    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
    header_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
    title = Gtk.Label(label="Corsair HS80 RGB Wireless", xalign=0)
    title.get_style_context().add_class("dashboard-title")
    ids = Gtk.Label(label="Receiver 1b1c:0a6b  •  Headset 1b1c:0a6a", xalign=0)
    ids.get_style_context().add_class("dashboard-subtitle")
    header_text.pack_start(title, False, False, 0)
    header_text.pack_start(ids, False, False, 0)
    header.pack_start(header_text, True, True, 0)
    badge = Gtk.Label(label="OFFLINE")
    badge.get_style_context().add_class("dashboard-badge")
    badge.get_style_context().add_class("badge-offline")
    header.pack_end(badge, False, False, 0)
    content.pack_start(header, False, False, 0)

    def make_card(title_text: str) -> tuple[Any, Any]:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.get_style_context().add_class("dashboard-card")
        heading = Gtk.Label(label=title_text, xalign=0)
        heading.get_style_context().add_class("dashboard-accent")
        card.pack_start(heading, False, False, 0)
        content.pack_start(card, False, False, 0)
        return card, heading

    telemetry_card, _ = make_card("TELEMETRIA")
    current_state = Gtk.Label(label="Estado atual: aguardando leitura", xalign=0)
    initial_cache = load_telemetry()
    cache_state = Gtk.Label(label=_cache_text(initial_cache), xalign=0)
    cache_state.set_line_wrap(True)
    battery_state = Gtk.Label(label=_battery_text(initial_cache), xalign=0)
    battery_state.get_style_context().add_class(
        _battery_class(initial_cache)
        if initial_cache is not None
        else "dashboard-muted"
    )
    telemetry_card.pack_start(current_state, False, False, 0)
    telemetry_card.pack_start(cache_state, False, False, 0)
    telemetry_card.pack_start(battery_state, False, False, 0)

    audio_card, _ = make_card("ÁUDIO • PIPEWIRE / WIREPLUMBER")
    audio_state_label = Gtk.Label(label=_audio_text(None), xalign=0)
    volume_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    volume_label = Gtk.Label(label="Volume", xalign=0)
    volume_scale = Gtk.Scale.new_with_range(
        Gtk.Orientation.HORIZONTAL, 0.0, 100.0, 1.0
    )
    volume_scale.set_draw_value(True)
    volume_scale.set_value_pos(Gtk.PositionType.RIGHT)
    volume_row.pack_start(volume_label, False, False, 0)
    volume_row.pack_start(volume_scale, True, True, 0)
    mute_button = Gtk.Button(label="Mute")
    mute_button.set_sensitive(False)
    audio_card.pack_start(audio_state_label, False, False, 0)
    audio_card.pack_start(volume_row, False, False, 0)
    audio_card.pack_start(mute_button, False, False, 0)

    preset_names = _preset_names()
    if preset_names:
        preset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        preset_selector = Gtk.ComboBoxText()
        for preset_name in preset_names:
            preset_selector.append_text(preset_name)
        preset_selector.set_active(0)
        apply_preset_button = Gtk.Button(label="Aplicar preset")
        preset_row.pack_start(preset_selector, True, True, 0)
        preset_row.pack_start(apply_preset_button, False, False, 0)
        audio_card.pack_start(preset_row, False, False, 0)
    else:
        preset_selector = None
        apply_preset_button = None
        preset_note = Gtk.Label(
            label="Nenhum preset EasyEffects em ~/.config/easyeffects/output/",
            xalign=0,
        )
        preset_note.get_style_context().add_class("dashboard-muted")
        audio_card.pack_start(preset_note, False, False, 0)

    state: dict[str, Any] = {
        "destroyed": False,
        "poll_lock": threading.Lock(),
        "suppress_volume": False,
        "volume_source": 0,
    }

    def render_snapshot(
        telemetry: Telemetry, cached: Telemetry | None, audio: AudioState
    ) -> bool:
        if state["destroyed"]:
            return False
        label = _status_label(telemetry.status)
        current_state.set_text(f"Estado atual: {label}")
        badge.set_text(label)
        context = badge.get_style_context()
        for status_class in ("badge-wireless", "badge-usb", "badge-offline"):
            context.remove_class(status_class)
        context.add_class(_badge_class(telemetry.status))
        cache_state.set_text(_cache_text(cached))
        battery_state.set_text(_battery_text(telemetry))
        battery_context = battery_state.get_style_context()
        for css_class in (
            "dashboard-muted",
            "dashboard-battery-charging",
            "dashboard-battery-charged",
            "dashboard-battery-critical",
        ):
            battery_context.remove_class(css_class)
        battery_context.add_class(_battery_class(telemetry))
        audio_state_label.set_text(_audio_text(audio))
        mute_button.set_sensitive(audio.available)
        if audio.available:
            mute_button.set_label("Unmute" if audio.muted else "Mute")
            state["suppress_volume"] = True
            volume_scale.set_value((audio.volume or 0.0) * 100)
            state["suppress_volume"] = False
        else:
            mute_button.set_label("Mute")
        volume_scale.set_sensitive(audio.available)
        return False

    def update_audio(audio: AudioState) -> bool:
        if state["destroyed"]:
            return False
        audio_state_label.set_text(_audio_text(audio))
        mute_button.set_sensitive(audio.available)
        volume_scale.set_sensitive(audio.available)
        if audio.available:
            mute_button.set_label("Unmute" if audio.muted else "Mute")
            state["suppress_volume"] = True
            volume_scale.set_value((audio.volume or 0.0) * 100)
            state["suppress_volume"] = False
        else:
            mute_button.set_label("Mute")
        return False

    def poll() -> bool:
        if state["destroyed"]:
            return False
        poll_lock = state["poll_lock"]
        if poll_lock.acquire(blocking=False):
            def work() -> None:
                try:
                    telemetry = collect_telemetry()
                    saved = save_telemetry(telemetry)
                    cached = load_telemetry()
                    telemetry = (
                        cached
                        if saved and cached is not None
                        else _preserve_cached_battery(telemetry, cached)
                    )
                    audio = get_audio_state()
                    GLib.idle_add(render_snapshot, telemetry, cached, audio)
                except OSError:
                    LOGGER.exception("Falha ao atualizar o painel HS80")
                finally:
                    poll_lock.release()

            threading.Thread(target=work, daemon=True, name="hs80-dashboard-poll").start()
        return True

    def apply_volume() -> bool:
        state["volume_source"] = 0
        if state["destroyed"]:
            return False
        requested_volume = volume_scale.get_value() / 100.0

        def work() -> None:
            audio = set_volume(requested_volume)
            GLib.idle_add(update_audio, audio)

        threading.Thread(target=work, daemon=True, name="hs80-dashboard-volume").start()
        return False

    def volume_changed(_scale: Any) -> None:
        del _scale
        if state["suppress_volume"] or state["destroyed"]:
            return
        source_id = state["volume_source"]
        if source_id:
            GLib.source_remove(source_id)
        state["volume_source"] = GLib.timeout_add(
            VOLUME_DEBOUNCE_MS, apply_volume
        )

    def mute_clicked(_button: Any) -> None:
        del _button

        def work() -> None:
            audio = toggle_mute()
            GLib.idle_add(update_audio, audio)

        threading.Thread(target=work, daemon=True, name="hs80-dashboard-mute").start()

    def preset_clicked(_button: Any) -> None:
        del _button
        if preset_selector is None:
            return
        preset_name = preset_selector.get_active_text()
        if not preset_name:
            return
        audio_state_label.set_text(f"Carregando preset: {preset_name}")

        def work() -> None:
            try:
                result = subprocess.run(
                    ["easyeffects", "--load-preset", preset_name],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=5.0,
                )
                if result.returncode != 0:
                    detail = result.stderr.strip() or result.stdout.strip()
                    LOGGER.warning(
                        "EasyEffects nao carregou perfil %s: %s", preset_name, detail
                    )
                    message = f"Falha ao carregar preset: {preset_name}"
                else:
                    message = f"Preset aplicado: {preset_name}"
            except (OSError, subprocess.TimeoutExpired) as error:
                LOGGER.warning(
                    "Falha ao carregar perfil EasyEffects %s: %s", preset_name, error
                )
                message = f"EasyEffects indisponível: {error}"
            GLib.idle_add(show_preset_result, message)

        threading.Thread(target=work, daemon=True, name="hs80-dashboard-preset").start()

    def show_preset_result(message: str) -> bool:
        if not state["destroyed"]:
            audio_state_label.set_text(message)
        return False

    volume_scale.connect("value-changed", volume_changed)
    mute_button.connect("clicked", mute_clicked)
    if apply_preset_button is not None:
        apply_preset_button.connect("clicked", preset_clicked)
    def window_destroyed(_window: Any) -> None:
        del _window
        state["destroyed"] = True
        source_id = state["volume_source"]
        if source_id:
            GLib.source_remove(source_id)
            state["volume_source"] = 0

    window.connect("destroy", window_destroyed)
    GLib.timeout_add(POLL_INTERVAL_MS, poll)
    poll()
    window.show_all()
    return window


def run() -> None:
    """Abre o painel como aplicacao independente."""
    Gtk, GLib, Gdk = _load_gtk()
    del GLib, Gdk
    window = create_dashboard_window()
    window.connect("destroy", Gtk.main_quit)
    Gtk.main()

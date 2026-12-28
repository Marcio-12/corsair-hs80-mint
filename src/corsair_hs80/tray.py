"""Bandeja GTK3/AppIndicator com operacoes de sistema fora da thread da UI."""

from __future__ import annotations

import fcntl
import logging
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from .audio_ctl import toggle_mute
from .dashboard import create_dashboard_window
from .telemetry import (
    Telemetry,
    collect_telemetry,
    compute_battery_label,
    load_telemetry,
    _preserve_cached_battery,
    save_telemetry,
)
from .voice_alert import BatteryAlertMonitor

LOGGER = logging.getLogger(__name__)
POLL_INTERVAL_MS = 5_000
EASYEFFECTS_PRESETS = Path.home() / ".config/easyeffects/output"


def _load_gtk() -> tuple[Any, Any, Any]:
    """Importa GTK3 e uma implementacao AppIndicator instalada no sistema."""
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    for namespace in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(namespace, "0.1")
            module = __import__(f"gi.repository.{namespace}", fromlist=["Indicator"])
            return Gtk, GLib, module
        except (ImportError, ValueError):
            continue
    raise RuntimeError(
        "Instale GTK3 e AyatanaAppIndicator3 ou AppIndicator3 para usar a bandeja."
    )


def _status_text(state: Telemetry | None) -> str:
    if state is None:
        return "Status do fone: aguardando leitura"
    labels = {"wireless": "Wireless (receiver)", "usb": "USB", "offline": "Offline"}
    battery = "desconhecida"
    if state.battery_pct is not None:
        battery = compute_battery_label(state.battery_pct, state.charging)
        if state.battery_pct <= 10:
            battery = f"{battery} • CRÍTICA"
    return f"Status: {labels[state.status]} | Bateria: {battery}"


def _preset_names() -> list[str]:
    try:
        return sorted(path.stem for path in EASYEFFECTS_PRESETS.glob("*.json"))
    except OSError as error:
        LOGGER.warning("Nao foi possivel listar perfis EasyEffects: %s", error)
        return []


def run() -> None:
    """Inicia o indicador e atualiza seu estado sem bloquear o loop GTK."""
    Gtk, GLib, indicator_module = _load_gtk()
    indicator = indicator_module.Indicator.new(
        "corsair-hs80",
        "audio-headphones",
        indicator_module.IndicatorCategory.APPLICATION_STATUS,
    )
    indicator.set_status(indicator_module.IndicatorStatus.ACTIVE)

    menu = Gtk.Menu()
    status_item = Gtk.MenuItem(label=_status_text(load_telemetry()))
    status_item.set_sensitive(False)
    menu.append(status_item)

    mute_item = Gtk.MenuItem(label="Alternar mute")
    menu.append(mute_item)

    dashboard_item = Gtk.MenuItem(label="Abrir painel iCUE")
    menu.append(dashboard_item)

    presets_item = Gtk.MenuItem(label="Perfis EasyEffects")
    presets_menu = Gtk.Menu()
    open_item = Gtk.MenuItem(label="Abrir EasyEffects")
    presets_menu.append(open_item)

    def preset_selected(_item: Any, name: str) -> None:
        del _item
        load_preset(name)

    for preset_name in _preset_names():
        preset_item = Gtk.MenuItem(label=f"Recarregar: {preset_name}")
        preset_item.connect("activate", preset_selected, preset_name)
        presets_menu.append(preset_item)
    presets_item.set_submenu(presets_menu)
    menu.append(presets_item)

    quit_item = Gtk.MenuItem(label="Sair")
    quit_item.connect("activate", Gtk.main_quit)
    menu.append(quit_item)
    menu.show_all()
    indicator.set_menu(menu)

    lock = threading.Lock()
    dashboard: dict[str, Any] = {"window": None}
    battery_alerts = BatteryAlertMonitor()

    def open_dashboard(_item: Any) -> None:
        del _item
        window = dashboard["window"]
        if window is not None:
            window.present()
            return
        window = create_dashboard_window()
        dashboard["window"] = window
        def dashboard_closed(_window: Any) -> None:
            del _window
            dashboard["window"] = None

        window.connect("destroy", dashboard_closed)

    def update_status(state: Telemetry) -> bool:
        status_item.set_label(_status_text(state))
        return False

    def poll() -> bool:
        if lock.acquire(blocking=False):
            def work() -> None:
                try:
                    state = collect_telemetry()
                    saved = save_telemetry(state)
                    cached = load_telemetry()
                    state = (
                        cached
                        if saved and cached is not None
                        else _preserve_cached_battery(state, cached)
                    )
                    battery_alerts.update(state)
                    GLib.idle_add(update_status, state)
                except OSError:
                    LOGGER.exception("Falha ao atualizar status do HS80")
                finally:
                    lock.release()

            threading.Thread(target=work, daemon=True, name="hs80-poll").start()
        return True

    def toggle_audio(_item: Any) -> None:
        del _item

        def work() -> None:
            state = toggle_mute()
            if not state.available:
                LOGGER.warning("Nao foi possivel alternar mute: %s", state.error)
            GLib.idle_add(update_mute_label, state)

        threading.Thread(target=work, daemon=True, name="hs80-mute").start()

    def update_mute_label(state: Any) -> bool:
        mute_item.set_label(
            "Alternar mute (sink indisponivel)"
            if not state.available
            else f"Alternar mute ({'mutado' if state.muted else 'com audio'})"
        )
        return False

    def open_easyeffects(_item: Any) -> None:
        del _item

        def work() -> None:
            try:
                subprocess.Popen(["easyeffects"], start_new_session=True)
            except OSError as error:
                LOGGER.warning("Nao foi possivel abrir EasyEffects: %s", error)

        threading.Thread(target=work, daemon=True, name="hs80-easyeffects").start()

    def load_preset(name: str) -> None:
        def work() -> None:
            try:
                result = subprocess.run(
                    ["easyeffects", "--load-preset", name],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=5.0,
                )
                if result.returncode != 0:
                    LOGGER.warning(
                        "EasyEffects nao carregou perfil %s: %s",
                        name,
                        result.stderr.strip() or result.stdout.strip(),
                    )
            except (OSError, subprocess.TimeoutExpired) as error:
                LOGGER.warning("Falha ao carregar perfil EasyEffects %s: %s", name, error)

        threading.Thread(target=work, daemon=True, name="hs80-preset").start()

    mute_item.connect("activate", toggle_audio)
    dashboard_item.connect("activate", open_dashboard)
    open_item.connect("activate", open_easyeffects)
    GLib.timeout_add(POLL_INTERVAL_MS, poll)
    poll()
    Gtk.main()


def main() -> None:
    """Ponto de entrada da aplicacao de bandeja."""
    lock_file = open("/tmp/corsair-hs80-tray.lock", "a")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_file.close()
        sys.exit(0)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        run()
    except (ImportError, RuntimeError) as error:
        LOGGER.error("%s", error)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()

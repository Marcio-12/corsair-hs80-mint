# corsair-hs80-mint

<img width="700" height="590" alt="Captura de Tela 2026-12-27 18-26-58 200" src="https://github.com/user-attachments/assets/59181ce8-e0b8-4af1-ac30-807d9dadfb0a" />


Monitor de bateria, estado de carregamento e alertas de voz, com controle de
audio PipeWire, para o Corsair HS80 RGB Wireless no Linux Mint Cinnamon. A
descoberta reconhece o receiver USB (`1b1c:0a6b`) e o headset USB (`1b1c:0a6a`)
pelos atributos do sysfs, sem presumir nomes `hidraw` fixos.

## Indice numerado de funcoes

Os numeros apontam para as linhas de definicao no codigo-fonte:

1. `device_finder.py`: `HIDDevice` (21), `classify_device` (31),
   `_read_ids` (44), `find_devices` (66).
2. `audio_ctl.py`: `AudioState` (15), `_run_wpctl` (24),
   `get_audio_state` (34), `set_volume` (56), `set_muted` (70),
   `toggle_mute` (82).
3. `telemetry.py`: `Telemetry` (35), `compute_battery_label` (47),
   `_read_battery_with_throttle` (60), `collect_telemetry` (94),
   `save_telemetry` (130), `load_telemetry` (158).
4. `bragi.py`: `_report_descriptor` (21), `vendor_usage_pages` (32),
   `detect_vendor_collections` (76), `_parse_battery_response` (97),
   `read_battery` (106).
5. `dashboard.py`: `_load_gtk` (101), `_status_label` (111),
   `_badge_class` (116), `_battery_text` (123), `_battery_class` (130),
   `_cache_text` (142), `_audio_text` (152), `_preset_names` (164),
   `create_dashboard_window` (173), `run` (437).
6. `voice_alert.py`: `play_voice_alert` (13), `BatteryAlertMonitor` (39).
7. `tray.py`: `_load_gtk` (29), `_status_text` (48), `_preset_names` (60),
   `run` (68), `main` (208).

## Requisitos

- Linux Mint Cinnamon, Python 3.10+ e PipeWire/WirePlumber (`wpctl`).
- Para a bandeja: GTK3 e AyatanaAppIndicator3 ou AppIndicator3 fornecidos pelos
  pacotes do sistema. Nenhuma dependencia KDE/KF6 e usada ou requerida.
- Alertas de voz opcionais: `spd-say` (Speech Dispatcher); `espeak-ng` e usado
  como fallback. Sem ambos, o aplicativo continua funcionando sem alertas.
- EasyEffects e opcional; os itens para abrir/carregar perfis aparecem quando
  o programa esta instalado e ha presets em
  `~/.config/easyeffects/output/`.

## Instalacao e uso

### Instalação rápida (1 comando)

No terminal, clone e instale o projeto com:

```bash
git clone https://github.com/SEU_USUARIO/corsair-hs80-mint.git && cd corsair-hs80-mint && chmod +x install.sh && ./install.sh
```

Troque `SEU_USUARIO` pelo usuario ou organizacao que hospeda o repositorio. O
script instala as dependencias, cria `.venv`, instala o projeto e configura a
regra udev e os atalhos do menu e autostart.

### Instalação manual

Instale as dependencias do sistema:

```bash
sudo apt update
sudo apt install git python3 python3-venv python3-pip python3-gi \
  gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 wireplumber
```

Se o pacote Ayatana nao estiver disponivel na sua versao do Mint, instale o
pacote AppIndicator equivalente (`gir1.2-appindicator3-0.1`). Para alertas de
voz, instale opcionalmente `speech-dispatcher` (`spd-say`) ou `espeak-ng`;
EasyEffects tambem e opcional.

Clone o repositorio publico e instale o projeto em um ambiente virtual. Troque
`SEU_USUARIO` pelo usuario/organizacao que hospeda o repositorio:

```bash
git clone https://github.com/SEU_USUARIO/corsair-hs80-mint.git
cd corsair-hs80-mint
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
corsair-hs80-tray
```

O `--system-site-packages` permite que o ambiente virtual use GTK3/PyGObject
instalado pelos pacotes do Mint.

O comando `corsair-hs80-tray` inicia o indicador. O menu exibe o status
observado, abre o painel de controle iCUE, alterna mute no sink de audio
padrao, abre EasyEffects, carrega um preset de saida e encerra o programa.
O painel mostra telemetria/cache e oferece controles de volume, mute e presets
EasyEffects. O volume tambem e controlavel pela API Python `set_volume(0.0..1.0)`
em `corsair_hs80.audio_ctl`.

O monitor de voz anuncia `"Battery low"` uma vez quando a bateria chega a 10%
ou menos sem cabo, e `"Battery complete"` uma vez ao chegar a 100% com cabo.
O alerta baixo rearma acima de 15% ou ao conectar; o de carga completa rearma
abaixo de 98% ou ao desconectar.

Instale a regra udev do projeto para permitir acesso HID pelo usuario da
sessao:

```bash
sudo install -m 0644 packaging/99-corsair-hs80.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw
```

Desconecte e reconecte o receiver/headset, ou reinicie a sessao, para aplicar
`uaccess`.

Para habilitar o autostart do Cinnamon:

```bash
mkdir -p ~/.config/autostart
cp packaging/corsair-hs80-tray.desktop ~/.config/autostart/
```

O `install.sh` grava automaticamente o caminho absoluto do executavel nos dois
atalhos. Se fizer a instalacao manual, edite `Exec=` nos arquivos `.desktop`
para apontar ao caminho absoluto de `.venv/bin/corsair-hs80-tray`.

## Status e seguranca

`wireless` indica que o receiver foi encontrado; `usb` indica que o headset
apareceu como dispositivo USB; `offline` indica que nenhum dos dois foi
encontrado. A presenca do receiver, isoladamente, nao confirma que o headset
esteja pareado ou conectado por radio. O ultimo estado observado e armazenado
em JSON sob `$XDG_STATE_HOME/corsair-hs80/telemetry.json` (ou
`~/.local/state/corsair-hs80/telemetry.json`).

O detector analisa `report_descriptor` em sysfs e reconhece as colecoes vendor
`FF40`, `FF41`, `FF42` e `FF58` nos produtos HS80 conhecidos. Para o receiver,
o leitor envia a consulta BRAGI de bateria de 65 bytes e aguarda ate cinco
respostas de 65 bytes com timeout de 0,5 s por leitura. Ele aceita somente uma
resposta com a propriedade `0x0F` e valor entre 0 e 100%; erros, timeout ou
resposta invalida deixam `battery_pct` em `null` ate a primeira leitura valida.
Depois disso, o ultimo percentual valido e seu `updated_at` sao preservados ate
uma nova leitura valida. A consulta usa `os.open`, `os.write` e `os.read` em
modo nao bloqueante, com intervalo minimo de 30 segundos. Nao ativa software
mode nem envia comandos de LED. `charging` e
inferido do estado de conexao: `usb` significa carregando, `wireless` significa
descarregando e `offline` deixa o estado desconhecido. O painel e a bandeja
usam esse estado para formatar o rotulo da bateria e os alertas. Com cabo
conectado, 99% sustentados por cinco minutos sao promovidos a bateria completa;
leituras inferiores ou a desconexao reiniciam essa contagem. Percentuais de 10%
ou menos recebem destaque critico e disparam o alerta de voz uma vez por
transicao.
Se `wpctl` nao encontrar um sink padrao, o controle de audio retorna estado
indisponivel sem tentar criar ou selecionar um sink.

## Testes

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m compileall -q src tests
```

## Arquivos

- `src/corsair_hs80/device_finder.py`: descoberta dinamica pelo sysfs e
  classificacao dos dois IDs Corsair.
- `src/corsair_hs80/audio_ctl.py`: leitura/ajuste de volume e mute via `wpctl`.
- `src/corsair_hs80/telemetry.py`: estado e cache JSON atomico; valores de
  bateria, estado de carga e atualizacao limitada no tempo.
- `src/corsair_hs80/bragi.py`: parser de descritores e consulta BRAGI de bateria
  do receiver, sem comandos de LED ou software mode.
- `src/corsair_hs80/dashboard.py`: janela GTK3 com tema grafite, status,
  telemetria e controles de audio.
- `src/corsair_hs80/tray.py`: menu de bandeja GTK3/AppIndicator e tarefas em
  threads, com atualizacoes de UI via GLib.
- `src/corsair_hs80/voice_alert.py`: fala nao bloqueante e controle de repeticao
  dos alertas de bateria.
- `packaging/`: regra udev e autostart opcional do Cinnamon.

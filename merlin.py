# -*- coding: utf-8 -*-
"""
Merlin: assistente de voz para o PC.

Segure a tecla de falar (Ctrl direito, por padrão), fale e solte.
- Comandos simples (abrir programas, sites e pastas, volume, música, rolar,
  pesquisar) rodam na hora, sem IA.
- O resto vai para o Claude (Claude Code em modo não interativo), que pode
  usar o PowerShell e o script acoes.py para ver a tela, clicar e digitar.
- Esc duas vezes seguidas: para tudo.
"""
import ctypes
import datetime
import difflib
import glob
import json
import logging
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import winsound
from pathlib import Path

BASE = Path(__file__).resolve().parent
AREA = BASE / "area"
AREA.mkdir(exist_ok=True)
if sys.stdout is None:  # aberto sem console (pythonw, pelo atalho): saída vai para um arquivo
    sys.stdout = sys.stderr = open(AREA / "saida.txt", "w", encoding="utf-8", buffering=1)
for _nome in ("config", "comandos", "vocabulario"):  # primeira vez: copia os exemplos
    if not (BASE / f"{_nome}.json").exists() and (BASE / "exemplos" / f"{_nome}.json").exists():
        shutil.copyfile(BASE / "exemplos" / f"{_nome}.json", BASE / f"{_nome}.json")
CFG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
CMDS = json.loads((BASE / "comandos.json").read_text(encoding="utf-8"))

logging.basicConfig(filename=BASE / "merlin.log", level=logging.INFO,
                    format="%(asctime)s %(message)s", encoding="utf-8")


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)
    logging.info(msg)


try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


# ----------------------------------------------------------------- utilidades
def norm(t):
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def bip(freq=880, ms=70):
    if CFG.get("modo_silencioso"):
        return  # modo silencioso: nem bipe
    threading.Thread(target=winsound.Beep, args=(freq, ms), daemon=True).start()


user32 = ctypes.windll.user32
VK = {"volup": 0xAF, "voldown": 0xAE, "mute": 0xAD, "next": 0xB0, "prev": 0xB1,
      "play": 0xB3, "win": 0x5B, "alt": 0x12, "shift": 0x10, "ctrl": 0x11,
      "d": 0x44, "s": 0x53, "w": 0x57, "f4": 0x73, "enter": 0x0D, "backspace": 0x08,
      "a": 0x41, "c": 0x43, "f": 0x46, "p": 0x50, "t": 0x54, "v": 0x56, "x": 0x58, "y": 0x59, "z": 0x5A,
      "f5": 0x74, "f11": 0x7A, "left": 0x25, "right": 0x27, "mais": 0xBB, "menos": 0xBD}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]


def digitar(texto):
    """Digita texto (com acentos) na janela que estiver em foco, como se fosse o teclado."""
    for ch in texto:
        if ch == "\n":
            teclas("enter")
            continue
        for c in ch.encode("utf-16-le").decode("utf-16-le"):
            codigo = ord(c)
            unidades = [codigo] if codigo < 0x10000 else [0xD800 + ((codigo - 0x10000) >> 10),
                                                          0xDC00 + ((codigo - 0x10000) & 0x3FF)]
            for u in unidades:
                for flags in (0x4, 0x4 | 0x2):  # KEYEVENTF_UNICODE, depois soltar
                    inp = _INPUT(type=1)
                    inp.ki = _KEYBDINPUT(0, u, flags, 0, 0)
                    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.004)


def teclas(*nomes, vezes=1):
    """Aperta uma combinação (em ordem) e solta (ao contrário)."""
    for _ in range(vezes):
        for n in nomes:
            user32.keybd_event(VK[n], 0, 0, 0)
        for n in reversed(nomes):
            user32.keybd_event(VK[n], 0, 2, 0)


def rolar(cliques):
    user32.mouse_event(0x0800, 0, 0, int(cliques * 120), 0)


# ------------------------------------------------------------- monitores
def monitores():
    """Lista de (esquerda, topo, largura, altura), o principal primeiro."""
    import win32api
    lista = []
    for h, _, _ in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(h)
        l, t, r, b = info["Monitor"]
        lista.append((l, t, r - l, b - t, bool(info["Flags"] & 1)))
    lista.sort(key=lambda m: (not m[4], m[0]))
    return [m[:4] for m in lista]


def numero_monitor():
    n = int(CFG.get("monitor", 1))
    return n if 1 <= n <= len(monitores()) else 1


def monitor_atual():
    return monitores()[numero_monitor() - 1]


def mudar_monitor(alvo):
    """alvo: '1', '2', 'um', 'dois', 'principal', 'secundario', 'outro'... Salva no config."""
    total = len(monitores())
    mapa = {"1": 1, "um": 1, "principal": 1, "de cima": 1, "2": 2, "dois": 2, "secundario": 2,
            "da esquerda": 2, "da direita": 1}
    n = mapa.get(alvo) or (numero_monitor() % total) + 1
    n = min(n, total)
    CFG["monitor"] = n
    salvar_config("monitor")
    log(f"Monitor de atuação: {n}")
    return n


def salvar_config(*chaves):
    """Grava no config.json as chaves indicadas (ou monitor e microfone), preservando o resto."""
    cfg = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
    for k in chaves or ("monitor", "microfone"):
        if k in CFG:
            cfg[k] = CFG[k]
    (BASE / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def _atalho_inicio():
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Merlin.lnk"


def inicia_com_windows():
    return _atalho_inicio().exists()


def iniciar_com_windows(ligar):
    """Cria ou apaga o atalho do Merlin na pasta Inicializar do Windows."""
    caminho = _atalho_inicio()
    if ligar:
        import win32com.client
        s = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(caminho))
        s.TargetPath = str(BASE / ".venv" / "Scripts" / "pythonw.exe")
        s.Arguments = f'"{BASE / "merlin.py"}"'
        s.WorkingDirectory = str(BASE)
        s.IconLocation = str(BASE / "merlin_m.ico") + ",0"
        s.Description = "Merlin, assistente de voz"
        s.Save()
    elif caminho.exists():
        caminho.unlink()
    log("Inicia com o Windows: " + ("sim" if ligar else "não"))


def levar_nova_janela(anterior, segundos=6):
    """Espera a janela que acabou de abrir e a leva (maximizada) para o monitor de atuação."""
    import win32con
    import win32gui
    fim = time.time() + segundos
    while time.time() < fim:
        time.sleep(0.25)
        h = win32gui.GetForegroundWindow()
        if h and h != anterior and win32gui.GetWindowText(h):
            break
    else:
        return
    time.sleep(0.4)  # deixa a janela terminar de abrir
    l, t, w, hh = monitor_atual()
    x0, y0, x1, y1 = win32gui.GetWindowRect(h)
    cx = (x0 + x1) // 2
    if l <= cx < l + w:
        return  # já está no monitor certo
    try:
        win32gui.ShowWindow(h, win32con.SW_RESTORE)
        win32gui.SetWindowPos(h, 0, l + 40, t + 40, min(w - 80, x1 - x0), min(hh - 80, y1 - y0),
                              win32con.SWP_NOZORDER)
        win32gui.ShowWindow(h, win32con.SW_MAXIMIZE)
    except Exception as e:
        log(f"Não consegui mover a janela: {e!r}")


# ------------------------------------------------------------------------ voz
def limpar_para_fala(t):
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"https?://\S+", "o link", t)
    t = re.sub(r"[*_#`>|]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def efeitos_voz(audio, taxa, tom=0.0, graves_db=0.0):
    """Engrossa a voz (tom em semitons, negativo = mais grave) e reforça os graves."""
    import fractions
    import numpy as np
    from scipy.signal import lfilter, resample_poly
    if tom:
        r = fractions.Fraction(2 ** (-tom / 12)).limit_denominator(60)
        audio = resample_poly(audio, r.numerator, r.denominator)
    if graves_db:  # filtro "low shelf" em 180 Hz (receita RBJ)
        a_ = 10 ** (graves_db / 40)
        w0 = 2 * math.pi * 180 / taxa
        alfa = math.sin(w0) / 2 * math.sqrt(2)
        c, raiz = math.cos(w0), 2 * math.sqrt(a_) * alfa
        b = [a_ * ((a_ + 1) - (a_ - 1) * c + raiz), 2 * a_ * ((a_ - 1) - (a_ + 1) * c),
             a_ * ((a_ + 1) - (a_ - 1) * c - raiz)]
        a = [(a_ + 1) + (a_ - 1) * c + raiz, -2 * ((a_ - 1) + (a_ + 1) * c),
             (a_ + 1) + (a_ - 1) * c - raiz]
        audio = lfilter(b, a, audio)
    pico = float(np.abs(audio).max()) or 1.0
    return (audio * (0.9 / pico)).astype("float32")


def dividir_frases(t):
    partes = re.split(r"(?<=[.!?…])\s+", t)
    frases, atual = [], ""
    for p in partes:
        atual = f"{atual} {p}".strip()
        if len(atual) >= 40:
            frases.append(atual)
            atual = ""
    if atual:
        frases.append(atual)
    return frases


class Voz:
    """Fala frase a frase: a primeira começa a tocar enquanto a próxima é gerada.

    Motores (config "motor_voz"): "piper" (offline, rápido), "online" (vozes neurais
    da Microsoft, precisa de internet) e "sapi" (voz antiga do Windows).
    """

    def __init__(self):
        import sounddevice as sd
        self.sd = sd
        self.motor = CFG.get("motor_voz", "piper")
        self.vel = float(CFG.get("velocidade_voz", 1.0))
        self.ultima = ""
        self.gen = 0
        self.tocando = False
        self.q_txt = queue.Queue()
        self.q_som = queue.Queue()
        self._piper = None
        self._sapi = None
        threading.Thread(target=self._sintetizar, daemon=True).start()
        threading.Thread(target=self._tocar, daemon=True).start()

    @property
    def falando(self):
        return self.tocando or not self.q_txt.empty() or not self.q_som.empty()

    def falar(self, texto, forcar=False):
        texto = limpar_para_fala(texto)
        if not texto:
            return
        self.calar()
        self.ultima = texto
        if CFG.get("modo_silencioso") and not forcar:
            return  # modo silencioso: a resposta fica só na ilha
        for f in dividir_frases(texto):
            self.q_txt.put((self.gen, f))

    def falar_mais(self, texto):
        """Acrescenta à fala atual, sem interromper (usada para falar a resposta enquanto ela chega)."""
        texto = limpar_para_fala(texto)
        if not texto:
            return
        if not self.falando:
            self.ultima = ""
        self.ultima = f"{self.ultima} {texto}".strip()
        if CFG.get("modo_silencioso"):
            return
        for f in dividir_frases(texto):
            self.q_txt.put((self.gen, f))

    def calar(self):
        self.gen += 1
        if self.tocando:
            self.sd.stop()

    # -------------------------------------------------------------- motores
    def _gerar(self, frase):
        import numpy as np
        motor = self.motor
        if motor == "online":
            try:
                return self._online(frase)
            except Exception as e:
                log(f"Voz online falhou ({e!r}); usando a offline.")
                motor = "piper"
        if motor == "piper":
            try:
                return self._piper_gerar(frase)
            except Exception as e:
                log(f"Piper falhou ({e!r}); usando a voz do Windows.")
        return self._sapi_gerar(frase)

    def _piper_gerar(self, frase):
        import numpy as np
        if self._piper is None:
            import warnings
            warnings.filterwarnings("ignore", category=DeprecationWarning)
            from piper import PiperVoice
            from piper.config import SynthesisConfig
            nome = CFG.get("voz_offline", "pt_BR-faber-medium")
            self._piper = PiperVoice.load(str(BASE / "vozes" / f"{nome}.onnx"))
            f = 2 ** (CFG.get("voz_tom", 0) / 12)  # gera mais rápido e depois estica para engrossar
            self._piper_cfg = SynthesisConfig(
                length_scale=f / self.vel,
                noise_scale=CFG.get("voz_expressividade", 0.667),
                noise_w_scale=CFG.get("voz_variacao_ritmo", 0.8))
        pedacos = list(self._piper.synthesize(frase, syn_config=self._piper_cfg))
        audio = np.concatenate([p.audio_float_array for p in pedacos])
        taxa = pedacos[0].sample_rate
        return efeitos_voz(audio.astype("float32"), taxa, CFG.get("voz_tom", 0),
                           CFG.get("voz_graves", 0)), taxa

    def _online(self, frase):
        import asyncio
        import miniaudio
        import numpy as np
        import edge_tts

        async def baixar():
            mp3 = bytearray()
            taxa = f"{round((self.vel - 1) * 100):+d}%"
            com = edge_tts.Communicate(frase, CFG.get("voz_online", "pt-BR-AntonioNeural"), rate=taxa)
            async for c in com.stream():
                if c["type"] == "audio":
                    mp3 += c["data"]
            return bytes(mp3)
        mp3 = asyncio.run(asyncio.wait_for(baixar(), 8))
        d = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.FLOAT32, nchannels=1,
                             sample_rate=24000)
        return np.frombuffer(d.samples, dtype="float32").copy(), 24000

    def _sapi_gerar(self, frase):
        import numpy as np
        import pythoncom
        import win32com.client
        if self._sapi is None:
            pythoncom.CoInitialize()
            self._sapi = win32com.client.Dispatch("SAPI.SpVoice")
            for tok in self._sapi.GetVoices():
                if "maria" in tok.GetDescription().lower():
                    self._sapi.Voice = tok
            self._sapi.Rate = round((self.vel - 1) * 10)
        mem = win32com.client.Dispatch("SAPI.SpMemoryStream")
        fmt = win32com.client.Dispatch("SAPI.SpAudioFormat")
        fmt.Type = 18  # 16 kHz, 16 bits, mono
        mem.Format = fmt
        self._sapi.AudioOutputStream = mem
        self._sapi.Speak(frase)
        dados = bytes(mem.GetData())
        return np.frombuffer(dados, dtype=np.int16).astype("float32") / 32768, 16000

    # --------------------------------------------------------------- threads
    def _sintetizar(self):
        while True:
            g, frase = self.q_txt.get()
            if g != self.gen:
                continue
            try:
                audio, taxa = self._gerar(frase)
            except Exception as e:
                log(f"Erro na voz: {e!r}")
                continue
            if g == self.gen:
                self.q_som.put((g, audio, taxa))

    def _tocar(self):
        while True:
            g, audio, taxa = self.q_som.get()
            if g != self.gen:
                continue
            self.tocando = True
            try:
                self.sd.play(audio, taxa)
                fim = time.time() + len(audio) / taxa + 0.3
                while time.time() < fim and g == self.gen:
                    time.sleep(0.02)
                if g != self.gen:
                    self.sd.stop()
            finally:
                self.tocando = False


from ilha import Ilha  # noqa: E402


# ------------------------------------------------------------------- áudio
class Gravador:
    """Microfone sempre aberto (WASAPI, taxa nativa), convertido para 16 kHz."""
    TAXA = 16000

    def __init__(self):
        import collections
        import sounddevice as sd
        self.ouvintes = []  # funções que recebem cada bloco de 0,1 s (para a ativação por "Merlin")
        self.antes = collections.deque(maxlen=4)  # 0,4 s antes de começar
        self.frames = []
        self.ativo = False
        self.nivel = 0.0
        self.stream = None
        self.nome = ""
        self.apm = None
        self.abrir()

    def abrir(self):
        """(Re)abre o microfone escolhido no config (ou o padrão do Windows)."""
        import sounddevice as sd
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        sd._terminate()  # relê a lista de dispositivos (microfone trocado, headset religado)
        sd._initialize()
        dev, api = self._escolher(sd)
        info = sd.query_devices(dev)
        self.nome = info["name"]
        self.taxa_disp = int(info["default_samplerate"])
        self.canais = max(1, min(2, info["max_input_channels"]))
        g = math.gcd(self.TAXA, self.taxa_disp)
        self.up, self.down = self.TAXA // g, self.taxa_disp // g
        log(f"Microfone: {info['name']} ({api}, {self.taxa_disp} Hz)")
        self.stream = sd.InputStream(samplerate=self.taxa_disp, channels=self.canais,
                                     dtype="float32", device=dev,
                                     blocksize=self.taxa_disp // 10, callback=self._cb)
        self.stream.start()
        self._ligar_eco()

    # ------------------------------------------------- cancelamento de eco
    def _ligar_eco(self):
        """Tira do microfone o som que o próprio PC está tocando (WebRTC AEC + loopback da saída).

        "auto": liga só quando a saída de som não é o mesmo headset do microfone (caixas de som).
        """
        self.eco_ger = getattr(self, "eco_ger", 0) + 1  # encerra o loopback anterior
        self.apm = None
        modo = CFG.get("cancelar_eco", "auto")
        if modo is False or modo == "nao":
            return
        try:
            import soundcard as sc
            from livekit import rtc
            saida = sc.default_speaker()
            dispositivo = lambda n: (re.search(r"\((.*)\)", n) or re.search(r"(.*)", n)).group(1).strip().lower()
            if modo == "auto" and dispositivo(saida.name) == dispositivo(self.nome):
                log(f"Cancelamento de eco desligado (headset: {saida.name})")
                return
            self.apm = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=False,
                                                 high_pass_filter=True, auto_gain_control=False)
            self.apm_trava = threading.Lock()
            self.rtc = rtc
            threading.Thread(target=self._loopback, args=(saida.name, self.eco_ger), daemon=True).start()
            log(f"Cancelamento de eco ligado (saída: {saida.name})")
        except Exception as e:
            self.apm = None
            log(f"Cancelamento de eco indisponível: {e!r}")

    def _quadro(self, x):
        import numpy as np
        return self.rtc.AudioFrame((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes(), 16000, 1, len(x))

    def _loopback(self, nome_saida, ger):
        import numpy as np
        import pythoncom
        import soundcard as sc
        from scipy.signal import resample_poly
        pythoncom.CoInitialize()
        while ger == self.eco_ger:
            try:
                lb = sc.get_microphone(nome_saida, include_loopback=True)
                with lb.recorder(samplerate=48000, channels=1, blocksize=480) as r:
                    while ger == self.eco_ger:
                        d = r.record(numframes=4800)
                        x = resample_poly(d[:, 0] if d.ndim > 1 else d, 1, 3).astype("float32")
                        apm = self.apm
                        if apm is None:
                            break
                        with self.apm_trava:
                            for i in range(0, len(x) - 159, 160):
                                apm.process_reverse_stream(self._quadro(x[i:i + 160]))
            except Exception as e:
                log(f"Loopback do som: {e!r}")
                time.sleep(3)

    def _limpar_eco(self, x):
        import numpy as np
        apm = self.apm
        if apm is None:
            return x
        saida = []
        with self.apm_trava:
            for i in range(0, len(x) - 159, 160):
                q = self._quadro(x[i:i + 160])
                apm.process_stream(q)
                saida.append(np.frombuffer(bytes(q.data), np.int16).astype("float32") / 32768)
        return np.concatenate(saida) if saida else x

    @staticmethod
    def microfones():
        import sounddevice as sd
        apis = sd.query_hostapis()
        wasapi = next((i for i, a in enumerate(apis) if "WASAPI" in a["name"]), None)
        return [d["name"] for d in sd.query_devices()
                if d["hostapi"] == wasapi and d["max_input_channels"] > 0 and "Steam Streaming" not in d["name"]]

    def _escolher(self, sd):
        apis = sd.query_hostapis()
        wasapi = next((i for i, a in enumerate(apis) if "WASAPI" in a["name"]), None)
        nome = (CFG.get("microfone") or "").lower()
        if wasapi is not None:
            if nome:
                for i, d in enumerate(sd.query_devices()):
                    if d["hostapi"] == wasapi and d["max_input_channels"] > 0 and nome in d["name"].lower():
                        return i, "WASAPI"
            dev = apis[wasapi]["default_input_device"]
            if dev >= 0:
                return dev, "WASAPI"
        return sd.default.device[0], "MME"

    def _cb(self, data, frames, t, status):
        from scipy.signal import resample_poly
        x = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]
        x = resample_poly(x, self.up, self.down).astype("float32")
        if self.apm is not None:
            try:
                x = self._limpar_eco(x)
            except Exception:
                pass
        self.nivel = float((x ** 2).mean() ** 0.5)
        if self.ativo:
            self.frames.append(x)
        else:
            self.antes.append(x)
        for f in self.ouvintes:
            f(x)

    def iniciar(self):
        self.frames = list(self.antes)
        self.ativo = True

    def parar(self):
        import numpy as np
        self.ativo = False
        audio = np.concatenate(self.frames) if self.frames else np.zeros(0, dtype="float32")
        try:  # guarda a última gravação, para conferir problemas de captação
            import wave
            with wave.open(str(AREA / "ultima_gravacao.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(self.TAXA)
                w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        except Exception:
            pass
        return audio


class Escuta:
    """Ativação por "Merlin": tudo roda no PC.

    1. Separa cada trecho de fala pelo volume (com ruído de fundo adaptativo).
    2. Um Whisper pequeno ("base", na placa de vídeo) transcreve só o começo do trecho.
    3. Se começar com "Merlin" (ou parecido: Merlim, Mérlin...), o trecho inteiro vira pedido.
       Se a pessoa disse só "Merlin", ele apita e espera o pedido em seguida.
    """
    NOMES = r"(?:ei |ok |oi |e |o )?(?:merlin|merlim|merlyn|merli|mer lin|mer lim|marlin|marlim|melin|mellin|berlin|berlim|merlo|merlon)\b"

    def __init__(self, grav, ao_acordar, ao_pedido, ao_desistir, pode_ouvir):
        import collections
        import numpy as np
        from faster_whisper import WhisperModel
        self.np = np
        self.portao = WhisperModel(CFG.get("modelo_ativacao", "base"), device=CFG.get("dispositivo_whisper", "cpu"),
                                   compute_type="int8", download_root=str(BASE / "modelos"))
        self.grav = grav
        self.ao_acordar, self.ao_pedido, self.ao_desistir, self.pode_ouvir = ao_acordar, ao_pedido, ao_desistir, pode_ouvir
        self.q = queue.Queue()
        self.trechos = queue.Queue()
        self.ligada = True
        self.pausada = False  # "Pausar o Merlin" no ícone: não ouve nada
        self.ditado = False  # modo ditado: todo trecho de fala vai para ao_ditado
        self.ao_ditado = None
        self.aguardando = 0  # até quando espera o pedido depois de um "Merlin" sozinho
        self.ruido = 0.004
        self.antes = collections.deque(maxlen=4)
        self.portao_trava = threading.Lock()
        self.trecho = None
        self.trecho_tipo = None
        self.trecho_durante_fala = False
        self.espera_tipo = "acordou"  # "acordou" (disse só "Merlin") ou "seguimento" (continuação da conversa)
        self.falando = lambda: False  # o Merlin está falando? (para a interrupção por voz)
        self.fala_atual = lambda: ""
        self.ao_interromper = lambda so_parar: None
        self.verificar_voz = None  # (audio) -> (é o usuário?, nota)
        self.transcrever = None  # o Whisper principal (para conferir falas curtas)
        self.registro = collections.deque(maxlen=200)  # o que o portão ouviu (area\escuta.txt)
        grav.ouvintes.append(self.q.put)
        threading.Thread(target=self._segmentar, daemon=True).start()
        threading.Thread(target=self._verificar, daemon=True).start()
        log("Ativação por voz ligada (diga 'Merlin')")

    @property
    def ouvindo_pedido(self):
        return time.time() < self.aguardando

    def _segmentar(self):
        np = self.np
        silencio = 0
        while True:
            x = self.q.get()
            nivel = float((x ** 2).mean() ** 0.5)
            limiar = max(0.012, self.ruido * 3.5)
            if self.trecho is None:
                self.ruido = 0.95 * self.ruido + 0.05 * min(nivel, 0.05)
                if nivel > limiar and not self.pausada and (self.ligada or self.ouvindo_pedido or self.ditado):
                    self.trecho = list(self.antes) + [x]
                    # o tipo é decidido quando a fala começa
                    self.trecho_tipo = "ditado" if self.ditado else ("pedido" if self.ouvindo_pedido else None)
                    self.trecho_durante_fala = bool(self.falando())
                    if self.trecho_tipo == "pedido":
                        self.aguardando = 0
                    silencio = 0
                else:
                    self.antes.append(x)
                    if self.aguardando and not self.ouvindo_pedido:
                        self.aguardando = 0
                        self.ao_desistir(self.espera_tipo)
                continue
            self.trecho.append(x)
            silencio = silencio + 1 if nivel < limiar else 0
            fim_silencio = 9 if self.trecho_tipo == "ditado" else 7  # 0,9 s no ditado, 0,7 s no resto
            if silencio >= fim_silencio or len(self.trecho) > 150:  # ou 15 s de fala
                audio = np.concatenate(self.trecho)
                self.trecho = None
                self.antes.clear()
                if len(audio) > 16000 * 0.45 or self.trecho_tipo:
                    self.trechos.put((audio, self.trecho_tipo, self.trecho_durante_fala))

    def _anotar(self, texto):
        self.registro.append(f"{time.strftime('%H:%M:%S')} {texto}")
        try:
            (AREA / "escuta.txt").write_text("\n".join(self.registro), encoding="utf-8")
        except Exception:
            pass

    PARE = r"(?:para|pare|parar|chega|silencio|cala a boca|cala boca|espera|ok obrigado|obrigado|valeu|ta bom|beleza|ja entendi|entendi)"

    def _portao(self, audio):
        inicio = Transcritor.normalizar(audio[: int(16000 * 2.2)])
        with self.portao_trava:
            segs, _ = self.portao.transcribe(inicio, language="pt", beam_size=2, initial_prompt="Merlin.",
                                             condition_on_previous_text=False, without_timestamps=True)
            return norm(" ".join(s.text for s in segs))

    def rascunho(self, audio):
        """Transcrição rápida e aproximada, para a legenda ao vivo. None se o modelo estiver ocupado."""
        if not self.portao_trava.acquire(blocking=False):
            return None
        try:
            segs, _ = self.portao.transcribe(Transcritor.normalizar(audio), language="pt", beam_size=1,
                                             condition_on_previous_text=False, without_timestamps=True,
                                             vad_filter=False)
            return " ".join(s.text for s in segs).strip()
        finally:
            self.portao_trava.release()

    def trecho_atual(self):
        """Áudio da fala em andamento, se for um pedido ou ditado (conversa solta na sala não é legendada)."""
        import numpy as np
        trecho = self.trecho
        if trecho is None or self.trecho_tipo not in ("pedido", "ditado"):
            return None
        return np.concatenate(list(trecho))

    def _e_eco(self, t):
        """O trecho é a própria voz do Merlin voltando pelo microfone?"""
        fala = set(norm(self.fala_atual() or "").split())
        palavras = [p for p in t.split() if p not in ("merlin", "merlim")]
        if not palavras or not fala:
            return False
        return sum(p in fala for p in palavras) / len(palavras) >= 0.75

    def _voz_do_usuario(self, audio, motivo):
        if not self.verificar_voz:
            return True
        ok, nota = self.verificar_voz(audio)
        if not ok:
            self._anotar(f"[outra voz {nota:.2f}] ignorado ({motivo})")
        return ok

    def _verificar(self):
        while True:
            audio, tipo, durante_fala = self.trechos.get()
            if not self.pode_ouvir() or self.pausada:
                continue
            if tipo == "ditado":
                if self.ditado and self.ao_ditado:
                    self.ao_ditado(audio)
                continue
            if tipo == "pedido":  # já chamou "Merlin" (ou é a continuação da conversa)
                origem = self.espera_tipo
                if not self._voz_do_usuario(audio, origem):
                    continue
                self.ao_pedido(audio, ja_ativado=True, origem=origem)
                self._tolerar_pausa()
                continue
            if self.ditado:
                continue
            if durante_fala and CFG.get("interromper_falando", True):
                self._interrupcao(audio)
                continue
            if not self.ligada:
                continue
            t = self._portao(audio)
            m = re.match(self.NOMES, t)
            self._anotar(("[MERLIN] " if m else "") + (t or "(nada)"))
            if not m or not self._voz_do_usuario(audio, "ativação"):
                continue
            resto = t[m.end():].strip()
            log(f"'Merlin' detectado: {t!r}")
            if resto or len(audio) > 16000 * 2.4:
                self.ao_pedido(audio, ja_ativado=False, origem="merlin")
                self._tolerar_pausa()
            else:
                self.esperar("acordou", 6)
                self.ao_acordar()

    def _interrupcao(self, audio):
        """Fala do usuário enquanto o Merlin fala: "Merlin, para", "chega"... ou um pedido novo."""
        t = self._portao(audio)
        if not t or self._e_eco(t):
            self._anotar(f"[eco ignorado] {t}")
            return
        m = re.match(self.NOMES, t)
        if not m and len(audio) < 16000 * 1.8 and self.transcrever:
            # fala curta: o modelo pequeno erra palavras soltas ("chega" vira "siga"); confere com o principal
            t2 = norm(self.transcrever(audio, dica="Chega. Para. Silêncio. Merlin, para."))
            if t2 and not self._e_eco(t2):
                t = t2
                m = re.match(self.NOMES, t)
        resto = t[m.end():].strip(" ,.") if m else t
        so_parar = re.fullmatch(self.PARE + r"(?: (?:merlin|por favor|ai))?", resto) is not None
        if not (m or so_parar) or not self._voz_do_usuario(audio, "interrupção"):
            self._anotar(f"[durante a fala] {t}")
            return
        self._anotar(f"[INTERROMPEU] {t}")
        log(f"Interrompido por voz: {t!r}")
        if so_parar or not resto:
            self.ao_interromper(so_parar)
        else:
            self.ao_interromper(False)
            self.ao_pedido(audio, ja_ativado=False, origem="interrupcao")

    def _tolerar_pausa(self):
        """Logo depois de um pedido, continua ouvindo um pouco: se a pessoa só fez uma pausa
        ("abre o... Stardew"), o resto da frase entra como continuação, sem precisar dizer "Merlin"."""
        seg = CFG.get("pausa_tolerada", 2.5)
        if seg and not self.ouvindo_pedido:
            self.esperar("continuacao", seg)

    def esperar(self, tipo, segundos):
        """Abre uma janela em que a próxima fala é tratada como pedido, sem precisar dizer "Merlin"."""
        self.espera_tipo = tipo
        self.aguardando = time.time() + segundos

    def cancelar(self):
        self.aguardando = 0


class ImpressaoVoz:
    """Reconhece a voz do usuário (modelo WeSpeaker, roda no processador em ~40 ms).

    O perfil (area\\perfil_voz.npy) vem do "Merlin, aprende minha voz" e das gravações pelo Ctrl
    (quem segura a tecla é o usuário). Com menos de 4 amostras, aceita qualquer voz.
    """
    ARQ = AREA / "perfil_voz.npy"
    MINIMO = 4

    def __init__(self):
        import numpy as np
        import sherpa_onnx
        self.np = np
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(BASE / "modelos" / "voz" / "wespeaker_resnet34.onnx"), num_threads=2)
        self.ext = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        self.amostras = list(np.load(self.ARQ)) if self.ARQ.exists() else []
        self.trava = threading.Lock()
        self._centro()
        log(f"Impressão de voz: {len(self.amostras)} amostras"
            + ("" if self.ativo else f" (ativa a partir de {self.MINIMO})"))

    @property
    def ativo(self):
        return len(self.amostras) >= self.MINIMO and CFG.get("so_minha_voz", True)

    def _centro(self):
        np = self.np
        if self.amostras:
            c = np.mean(self.amostras, axis=0)
            self.centro = c / np.linalg.norm(c)
        else:
            self.centro = None

    def vetor(self, audio):
        np = self.np
        with self.trava:
            s = self.ext.create_stream()
            s.accept_waveform(16000, Transcritor.normalizar(audio))
            s.input_finished()
            v = np.array(self.ext.compute(s))
        return v / (np.linalg.norm(v) or 1)

    def nota(self, audio):
        return float(self.vetor(audio) @ self.centro) if self.centro is not None else 1.0

    def verificar(self, audio):
        """(é o usuário?, nota). Falas curtas têm um limite mais tolerante."""
        if not self.ativo:
            return True, 1.0
        n = self.nota(audio)
        limite = CFG.get("limiar_voz", 0.40) if len(audio) > 16000 * 1.2 else CFG.get("limiar_voz_curta", 0.20)
        return n >= limite, n

    def adicionar(self, audio, salvar=True):
        if len(audio) < 16000 * 1.5 or float(abs(audio).max()) < 0.02:
            return False
        v = self.vetor(audio)
        if self.ativo and float(v @ self.centro) < 0.3:
            return False  # muito diferente do perfil: melhor não misturar
        self.amostras = (self.amostras + [v])[-40:]
        self._centro()
        if salvar:
            self.np.save(self.ARQ, self.np.array(self.amostras))
        return True

    def apagar(self):
        self.amostras = []
        self._centro()
        self.ARQ.unlink(missing_ok=True)


class Transcritor:
    DICA = ("Merlin, abre o Chrome. Abre a Steam, o Discord, o WhatsApp, o Spotify, o Obsidian "
            "e o PowerShell. Abre o YouTube. Aumenta o volume. Próxima música. "
            "Pesquisa no Google. Abre a pasta Downloads.")
    ALUCINACOES = {"obrigado por assistir", "legendas pela comunidade amara org",
                   "inscreva se no canal", "tchau", "obrigado", "e ai", "legenda adriana zanotto"}

    def __init__(self):
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        disp = CFG.get("dispositivo_whisper", "auto")
        if disp in ("cuda", "auto"):  # DLLs da NVIDIA instaladas pelo pip
            for d in glob.glob(str(BASE / ".venv" / "Lib" / "site-packages" / "nvidia" / "*" / "bin")):
                os.add_dll_directory(d)
                os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]
        if disp == "auto":  # placa NVIDIA? usa a GPU; senão, o processador
            try:
                import ctranslate2
                disp = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
            except Exception:
                disp = "cpu"
            CFG["dispositivo_whisper"] = disp  # só nesta execução (o porteiro usa o mesmo)
        if CFG.get("modelo_whisper", "auto") == "auto":  # no processador, o turbo fica lento demais
            CFG["modelo_whisper"] = "large-v3-turbo" if disp == "cuda" else "small"
        log(f"Whisper: '{CFG['modelo_whisper']}' em {disp}")
        from faster_whisper import WhisperModel
        t = time.time()
        try:
            self.m = WhisperModel(CFG["modelo_whisper"], device=disp, compute_type="int8",
                                  cpu_threads=6, download_root=str(BASE / "modelos"))
        except Exception as e:
            log(f"Whisper em {disp} falhou ({e}); usando CPU.")
            self.m = WhisperModel(CFG["modelo_whisper"], device="cpu", compute_type="int8",
                                  cpu_threads=6, download_root=str(BASE / "modelos"))
        import numpy as np
        self.trava = threading.Lock()  # o ditado e o Ctrl podem transcrever ao mesmo tempo
        self.transcrever(np.zeros(16000, dtype="float32"))  # aquece
        log(f"Whisper '{CFG['modelo_whisper']}' pronto em {time.time() - t:.1f}s")

    @staticmethod
    def normalizar(audio):
        """Sobe o volume de falas baixas (até 8x), para o Whisper e o filtro de voz não perderem palavras."""
        import numpy as np
        pico = float(np.abs(audio).max()) if len(audio) else 0.0
        if 0.01 <= pico < 0.5:
            audio = audio * min(8.0, 0.7 / pico)
        return audio.astype("float32")

    # ------------------------------------------------ vocabulário pessoal
    ARQ_VOCAB = BASE / "vocabulario.json"
    _vocab_mtime = None
    _vocab = {"palavras": [], "correcoes": {}}

    def vocab(self):
        """Lê o vocabulario.json de novo quando ele muda."""
        try:
            m = self.ARQ_VOCAB.stat().st_mtime
            if m != self._vocab_mtime:
                self._vocab = json.loads(self.ARQ_VOCAB.read_text(encoding="utf-8"))
                self._vocab.setdefault("palavras", [])
                self._vocab.setdefault("correcoes", {})
                self._vocab_mtime = m
        except (OSError, ValueError) as e:
            log(f"vocabulario.json ilegível: {e!r}")
        return self._vocab

    def salvar_vocab(self):
        self.ARQ_VOCAB.write_text(json.dumps(self._vocab, ensure_ascii=False, indent=2), encoding="utf-8")
        self._vocab_mtime = self.ARQ_VOCAB.stat().st_mtime

    def dica_padrao(self):
        palavras = ", ".join(self.vocab()["palavras"])
        return (self.DICA + " " + palavras + ".")[:700]  # o Whisper usa até ~224 tokens de dica

    def corrigir(self, texto):
        for errado, certo in self.vocab()["correcoes"].items():
            texto = re.sub(rf"(?<!\w){re.escape(errado)}(?!\w)", certo, texto, flags=re.I)
        return texto

    def transcrever(self, audio, dica=None):
        import numpy as np
        self.confianca = 1.0
        if len(audio) == 0 or float(np.abs(audio).max()) < 0.01:
            return ""  # silêncio: nada a transcrever
        audio = self.normalizar(audio)
        with self.trava:
            segs, _ = self.m.transcribe(audio, language="pt", beam_size=CFG.get("precisao_whisper", 5),
                                        vad_filter=True,
                                        vad_parameters={"min_silence_duration_ms": 500,
                                                        "speech_pad_ms": 300, "threshold": 0.35},
                                        initial_prompt=self.dica_padrao() if dica is None else (dica or None),
                                        condition_on_previous_text=False,
                                        without_timestamps=True)
            segs = list(segs)
            texto = " ".join(s.text for s in segs).strip()
        if segs:  # confiança: média do log-prob dos tokens, pesada pelo tamanho de cada trecho
            pesos = [max(1, len(s.text)) for s in segs]
            lp = sum(s.avg_logprob * p for s, p in zip(segs, pesos)) / sum(pesos)
            self.confianca = float(math.exp(lp))
        if norm(texto) in self.ALUCINACOES:
            return ""
        palavras = norm(texto).split()
        if len(palavras) >= 4 and len(set(palavras)) <= len(palavras) / 3:
            return ""  # "e aí e aí e aí e aí": o Whisper inventando em cima de ruído
        return self.corrigir(texto)


# ------------------------------------------------------- programas instalados
APPS = {}  # nome normalizado -> AppID


def carregar_apps():
    cache = BASE / "apps.json"
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW).stdout
        lista = json.loads(out)
        cache.write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        log(f"Não consegui listar os programas ({e}); usando a lista salva.")
        lista = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else []
    APPS.clear()
    for a in lista:
        APPS[norm(a["Name"])] = a["AppID"]
    log(f"{len(APPS)} programas no menu Iniciar")


def abrir_app(nome_normalizado):
    appid = APPS[nome_normalizado]
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{appid}"])


# --------------------------------------------------------- comandos rápidos
ABRIR = r"^(?:abre|abra|abrir|abri|inicia|inicie|executa|liga|entra|entre|vai|va)\b(?:\s+(?:no|na|nos|nas|o|a|os|as|pro|pra|para|em|meu|minha))*\s+(.+)$"
ENCHIMENTO = r"^(?:o|a|os|as|meu|minha|programa|aplicativo|app|site|pasta)\s+"


def resolver_alvo(alvo):
    """Devolve (tipo, valor, nome) ou None."""
    pasta = alvo.startswith("pasta ")
    while re.match(ENCHIMENTO, alvo):
        alvo = re.sub(ENCHIMENTO, "", alvo, count=1)
    alvo = alvo.strip()
    if not alvo:
        return None
    progs = {norm(k): v for k, v in CMDS["programas"].items()}
    sites = {norm(k): v for k, v in CMDS["sites"].items()}
    pastas = {norm(k): os.path.expandvars(v) for k, v in CMDS["pastas"].items()}
    ordem = [("pasta", pastas), ("site", sites), ("prog", progs)] if pasta else \
            [("prog", progs), ("site", sites), ("pasta", pastas)]
    for tipo, d in ordem:
        if alvo in d:
            return tipo, d[alvo], alvo
    if alvo in APPS:
        return "app", alvo, alvo
    # nome que aparece como palavra dentro do nome de um programa ("chrome")
    contem = [n for n in APPS if re.search(rf"\b{re.escape(alvo)}\b", n)]
    if contem:
        n = min(contem, key=len)
        return "app", n, n
    todos = list(progs) + list(sites) + list(pastas) + list(APPS)
    perto = difflib.get_close_matches(alvo, todos, n=1, cutoff=0.82)
    if perto:
        return resolver_alvo(perto[0])
    return None


def executar_alvo(tipo, valor):
    anterior = user32.GetForegroundWindow()
    _executar_alvo(tipo, valor)
    threading.Thread(target=levar_nova_janela, args=(anterior,), daemon=True).start()


def _executar_alvo(tipo, valor):
    if tipo == "prog":
        n = norm(valor)
        if n in APPS:
            abrir_app(n)
        else:
            os.startfile(valor)
    elif tipo == "app":
        abrir_app(valor)
    elif tipo == "site":
        os.startfile(valor)
    elif tipo == "pasta":
        os.startfile(valor)


NAVEGADORES = ("chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe")


def programa_ativo():
    try:
        import psutil
        import win32gui
        import win32process
        _, pid = win32process.GetWindowThreadProcessId(win32gui.GetForegroundWindow())
        return psutil.Process(pid).name().lower()
    except Exception:
        return ""


def comando_da_janela(t):
    """Comandos que agem no programa em foco ("fecha isso", "salva", "nova aba"...). None se não for um deles."""
    prog = programa_ativo()
    nav = prog in NAVEGADORES
    s = r"(?: (?:isso|isto|aqui|o arquivo|tudo|a pagina|essa pagina|ai))?"
    if re.fullmatch(r"(fecha|fechar|feche)(?: (?:isso|isto|aqui|ai))?", t):
        teclas("ctrl", "w") if nav else teclas("alt", "f4"); return ""
    if re.fullmatch(r"(fecha|fechar|feche) (a aba|essa aba|esta aba)", t):
        teclas("ctrl", "w"); return ""
    if re.fullmatch(r"(fecha|fechar|feche) (a janela|essa janela|esse programa|o programa)", t):
        teclas("alt", "f4"); return ""
    tabela = [
        (r"(salva|salvar|salve)" + s, ("ctrl", "s")),
        (r"(desfaz|desfazer|desfaca|ctrl z)" + s, ("ctrl", "z")),
        (r"(refaz|refazer|refaca)" + s, ("ctrl", "y")),
        (r"(copia|copiar|copie)" + s, ("ctrl", "c")),
        (r"(cola|colar|cole)" + s, ("ctrl", "v")),
        (r"(recorta|recortar|recorte)" + s, ("ctrl", "x")),
        (r"(seleciona|selecionar|selecione) tudo", ("ctrl", "a")),
        (r"(imprime|imprimir|imprima)" + s, ("ctrl", "p")),
        (r"(atualiza|atualizar|atualize|recarrega|recarregar|recarregue)" + s, ("f5",)),
        (r"(tela cheia|sai da tela cheia|modo tela cheia)", ("f11",)),
        (r"(aumenta|aumente|mais) (o )?zoom", ("ctrl", "mais")),
        (r"(diminui|diminua|menos) (o )?zoom", ("ctrl", "menos")),
    ]
    if nav:
        tabela += [
            (r"(nova aba|abre uma (nova )?aba|abre outra aba)", ("ctrl", "t")),
            (r"(reabre|reabrir|abre de novo) a (ultima )?aba( que fechei)?", ("ctrl", "shift", "t")),
            (r"(volta|voltar|volte)( a pagina| uma pagina| pagina)?", ("alt", "left")),
            (r"(avanca|avancar|avance)( a pagina| uma pagina)?", ("alt", "right")),
        ]
    for padrao, combo in tabela:
        if re.fullmatch(padrao, t):
            teclas(*combo)
            return ""
    m = re.fullmatch(r"(?:procura|procure|busca|busque|acha|ache) (?:na pagina|aqui|no texto|no documento) (?:por |a palavra )?(.+)", t)
    if m:
        teclas("ctrl", "f")
        time.sleep(0.25)
        digitar(m.group(1))
        return ""
    return None


# ------------------------------------------------- atalhos aprendidos
ARQ_APRENDIDOS = BASE / "aprendidos.json"
SEGURO = (r"^\s*(?:Start-Process|start|&\s*\"[^\"]*python\.exe\"\s+\"[^\"]*acoes\.py\"\s+(?:focar|mover|teclas|rolar)\b)")


def carregar_aprendidos():
    try:
        return json.loads(ARQ_APRENDIDOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"vistos": {}, "atalhos": {}}


def salvar_aprendidos(d):
    ARQ_APRENDIDOS.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def chave_pedido(t):
    t = re.sub(r"\b(por favor|merlin|ai|pra mim|agora)\b", "", norm(t))
    return re.sub(r"\s+", " ", t).strip()


def comandos_repetiveis(ferramentas):
    """Comandos do PowerShell que dá para repetir sem o Claude (abrir coisas, focar e mover janelas)."""
    cmds = []
    for f in ferramentas:
        if f["nome"] != "PowerShell":
            return None
        c = (f.get("entrada") or {}).get("command", "")
        linhas = [l for l in re.split(r"[;\n]", c) if l.strip()]
        if not linhas or not all(re.match(SEGURO, l, re.I) for l in linhas):
            return None
        cmds.append(c)
    return cmds or None


def comando_rapido(t):
    """t já normalizado. Devolve a frase a dizer, ou None se não for comando rápido."""
    if re.search(r"\bvolume\b", t) or re.search(r"\b(mais alto|mais baixo)\b", t):
        if re.search(r"\b(abaixa|abaixe|diminui|diminua|baixa|mais baixo|menos)\b", t):
            teclas("voldown", vezes=5); return ""
        if re.search(r"\b(aumenta|aumente|sobe|suba|mais alto|mais)\b", t):
            teclas("volup", vezes=5); return ""
    if re.fullmatch(r"(muta|mute|mudo|tira o som|silencia o som|volta o som|desmuta)", t):
        teclas("mute"); return ""
    if re.fullmatch(r"(pausa|pause|pausar|despausa|play|da play|continua|toca|tocar|solta a musica|pausa a musica|continua a musica)", t):
        teclas("play"); return ""
    if re.search(r"\bproxima (musica|faixa)\b|^(proxima|pula|pula a musica|passa a musica)$", t):
        teclas("next"); return ""
    if re.search(r"\b(musica|faixa) anterior\b|^(volta a musica|anterior)$", t):
        teclas("prev"); return ""
    if re.search(r"\b(rola|desce|descer|rolar) (pra|para) baixo\b|^(desce|rola)$", t):
        rolar(-6); return ""
    if re.search(r"\b(rola|sobe|subir|rolar) (pra|para) cima\b|^sobe$", t):
        rolar(6); return ""
    if re.search(r"\b(minimiza tudo|mostra a area de trabalho|esconde tudo)\b", t):
        teclas("win", "d"); return ""
    r = comando_da_janela(t)
    if r is not None:
        return r
    if re.search(r"\b(tira um print|captura de tela|print da tela|recorta a tela)\b", t):
        teclas("win", "shift", "s"); return ""
    if re.search(r"\bque horas (sao|e)\b", t):
        return "São " + datetime.datetime.now().strftime("%H:%M").replace(":", " e ") + "."
    if re.search(r"\bque dia (e|eh) hoje\b", t):
        meses = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
                 "agosto", "setembro", "outubro", "novembro", "dezembro"]
        dias = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
        d = datetime.date.today()
        return f"Hoje é {dias[d.weekday()]}, {d.day} de {meses[d.month - 1]}."
    m = re.match(r"^(?:pesquisa|pesquise|procura|procure|busca|busque|toca|coloca|poe)\s+(?:no |na )?youtube\s+(.+)$", t) \
        or re.match(r"^(?:pesquisa|pesquise|procura|procure|busca|busque|toca|coloca|poe)\s+(.+?)\s+no youtube$", t)
    if m:
        executar_alvo("site", "https://www.youtube.com/results?search_query=" + urllib.parse.quote(m.group(1)))
        return ""
    m = re.match(r"^(?:pesquisa|pesquise|busca|busque|procura|procure)\s+(?:no google|na internet)\s+(?:sobre\s+|por\s+)?(.+)$", t) \
        or re.match(r"^(?:pesquisa|pesquise)\s+(?:sobre\s+|por\s+)?(.+)$", t) \
        or re.match(r"^(?:pesquisa|pesquise|busca|busque|procura|procure)\s+(.+?)\s+no google$", t)
    if m:
        executar_alvo("site", "https://www.google.com/search?q=" + urllib.parse.quote(m.group(1)))
        return ""
    m = re.match(ABRIR, t)
    if m:
        r = resolver_alvo(m.group(1))
        if r:
            tipo, valor, _ = r
            executar_alvo(tipo, valor)
            return ""
    return None


# ------------------------------------------------------------------- Claude
INSTRUCOES = (BASE / "instrucoes_claude.md").read_text(encoding="utf-8").replace(
    "{PY}", str(BASE / ".venv" / "Scripts" / "python.exe")).replace(
    "{ACOES}", str(BASE / "acoes.py")).replace("{AREA}", str(AREA))
(AREA / "instrucoes.md").write_text(INSTRUCOES, encoding="utf-8")

# Memória no Obsidian (opcional, config "obsidian_vault"): o Merlin lê o vault todo,
# mas só escreve na pasta Merlin/ dentro dele.
VAULT = Path(CFG["obsidian_vault"]) if CFG.get("obsidian_vault") else None
MEM_MERLIN = VAULT / "Merlin" if VAULT else None
INDICE_MERLIN = MEM_MERLIN / "00 Índice do Merlin.md" if VAULT else None


def preparar_memoria():
    """Cria Merlin/ no vault, com as pastas e o índice, na primeira vez."""
    if not VAULT:
        return
    if not VAULT.is_dir():
        log(f"Vault do Obsidian não encontrado: {VAULT}. Memória desligada.")
        return
    for d in ("Perfil", "Preferências", "Projetos", "Referências", "Conversas"):
        (MEM_MERLIN / d).mkdir(parents=True, exist_ok=True)
    modelo = BASE / "exemplos" / "indice_merlin.md"
    if not INDICE_MERLIN.exists() and modelo.exists():
        INDICE_MERLIN.write_text(modelo.read_text(encoding="utf-8").replace(
            "{DATA}", datetime.date.today().isoformat()), encoding="utf-8")


def memoria_ligada():
    return bool(VAULT and INDICE_MERLIN.exists())


def _regra(ferramenta, pasta):
    return f"{ferramenta}(//{pasta.as_posix()}/**)"


def permissoes_claude():
    """Ferramentas do Claude do Merlin: lê tudo; Write/Edit só nas pastas de trabalho (area/ e, se houver, Merlin/ no vault)."""
    # acceptEdits: Write/Edit liberados só nas pastas de trabalho; fora delas, negado (sem ninguém para aprovar)
    args = ["--permission-mode", "acceptEdits",
            "--allowedTools", "PowerShell", "Read", "Grep", "Glob", "WebSearch", "WebFetch"]
    if memoria_ligada():
        args = ["--add-dir", str(MEM_MERLIN)] + args + [
            "--disallowedTools", f"PowerShell(*{VAULT.name}*)"]  # nada de mexer no vault pelo PowerShell
    return args


def escrever_instrucoes():
    """Instruções + índice atual da memória do Merlin (relido a cada conversa nova)."""
    texto = INSTRUCOES
    if memoria_ligada():
        texto = texto.replace("{MERLIN}", str(MEM_MERLIN)).replace("{VAULT}", str(VAULT)).replace(
            "{INDICE}", str(INDICE_MERLIN))
        indice = re.sub(r"^---.*?---\s*", "", INDICE_MERLIN.read_text(encoding="utf-8"), flags=re.S)
        texto += f"\n\n## Índice atual da sua memória ({INDICE_MERLIN.name})\n\n{indice.strip()}\n"
    else:  # sem vault: tira a seção de memória
        texto = re.sub(r"<!-- memoria -->.*?<!-- /memoria -->\s*", "", texto, flags=re.S)
    try:
        mons = monitores()
        desc = "; ".join(f"o {i} {'(principal) ' if i == 1 else ''}tem {m[2]}x{m[3]}"
                         for i, m in enumerate(mons, 1))
        texto = texto.replace("{MONITORES}", f"{len(mons)} monitor(es): {desc}")
    except Exception:
        texto = texto.replace("{MONITORES}", "monitores: rode `janelas` para ver")
    (AREA / "instrucoes.md").write_text(texto, encoding="utf-8")


preparar_memoria()


_trava_registro = threading.Lock()


def registrar_conversa(pedido, resposta):
    """Registro do dia em Merlin/Conversas/AAAA-MM-DD - Conversas.md (escrito pelo programa, não pelo Claude)."""
    if not CFG.get("registrar_conversas", True) or not memoria_ligada():
        return
    try:
        agora = datetime.datetime.now()
        dia = agora.strftime("%Y-%m-%d")
        nome = f"{dia} - Conversas"
        arq = MEM_MERLIN / "Conversas" / f"{nome}.md"
        curto = lambda s, n: (re.sub(r"\s+", " ", s).strip()[:n] + ("…" if len(s) > n else ""))
        linha = f"- **{agora:%H:%M}** {curto(pedido, 200)}\n  - Merlin: {curto(resposta, 300) or '(sem resposta)'}\n"
        with _trava_registro:
            novo = not arq.exists()
            arq.parent.mkdir(parents=True, exist_ok=True)
            with open(arq, "a", encoding="utf-8") as f:
                if novo:
                    f.write(f"---\ntipo: conversa\natualizado: {dia}\n---\n\n# Conversas de {agora:%d/%m/%Y}\n\n")
                f.write(linha)
            if novo:  # põe o dia no topo de "Conversas recentes" do índice (guarda os 10 últimos)
                ind = INDICE_MERLIN.read_text(encoding="utf-8")
                cab = "## Conversas recentes\n"
                if cab in ind:
                    antes, depois = ind.split(cab, 1)
                    linhas = [l for l in depois.splitlines() if l.startswith("- [[")]
                    linhas = ([f"- [[{nome}]]"] + linhas)[:10]
                    ind = antes + cab + "\n".join(linhas) + "\n"
                    ind = re.sub(r"^atualizado: .*$", f"atualizado: {dia}", ind, count=1, flags=re.M)
                    INDICE_MERLIN.write_text(ind, encoding="utf-8")
    except Exception as e:
        log(f"Registro da conversa falhou: {e!r}")


def achar_claude():
    p = shutil.which("claude")
    if p:
        return p
    cands = glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Claude-Data\*\claude-code\*\*\claude.exe")) + \
        glob.glob(os.path.expandvars(r"%APPDATA%\Claude\claude-code\*\*\claude.exe"))
    return max(cands, key=os.path.getmtime) if cands else None


PALAVRAS_ACAO = (r"\b(abre|abra|abrir|clica|clique|fecha|feche|manda|mande|envia|envie|escreve|escreva|digita|digite|"
                 r"procura|procure|pesquisa|pesquise|busca|busque|baixa|baixe|instala|instale|configura|configure|"
                 r"muda|mude|troca|troque|coloca|coloque|poe|ponha|salva|salve|apaga|apague|cria|crie|move|mova|"
                 r"copia|copie|cola|cole|toca|toque|pula|pule|liga|ligue|desliga|desligue|faz|faca|mostra|mostre|"
                 r"pdf|edital|documento|arquivo|pasta|tela|janela|aba|site|pagina|email|e-mail|mensagem|print|"
                 r"spotify|discord|chrome|whatsapp|steam|obsidian|word|excel|planilha|calendario|agenda)\b")
PERGUNTA = r"^(o que|que|qual|quais|quem|quanto|quantos|quantas|como|por que|porque|quando|onde|me explica|explica|me diz|diz|sera que|voce sabe|e verdade)\b"


def escolher_modelo(texto, anterior):
    """Pergunta simples vai para o modelo rápido; ação no PC ou tarefa longa vai para o principal."""
    t = norm(texto)
    rapido, principal = CFG.get("modelo_rapido", "haiku"), CFG.get("modelo_claude", "sonnet")
    if not CFG.get("escolher_modelo", True):
        return principal
    if len(t.split()) <= 4 and anterior and re.match(r"^(sim|nao|pode|isso|ok|continua|faz|e (o|a|os|as)|e ai|e agora)\b", t):
        return anterior  # continuação do pedido anterior: mesmo modelo
    if re.search(PALAVRAS_ACAO, t) or len(t.split()) > 30:
        return principal
    if re.match(PERGUNTA, t) or t.endswith("?") or len(t.split()) <= 12:
        return rapido
    return principal


def janela_ativa():
    """(título, programa) da janela em foco."""
    try:
        import psutil
        import win32gui
        import win32process
        h = win32gui.GetForegroundWindow()
        titulo = win32gui.GetWindowText(h)
        _, pid = win32process.GetWindowThreadProcessId(h)
        return titulo, psutil.Process(pid).name()
    except Exception:
        return "", ""


class Claude:
    """Claude Code sempre aberto (aquecido), recebendo pedidos por stream-json.

    - A resposta é falada enquanto chega, frase a frase.
    - Troca de modelo por pedido (rápido para perguntas, principal para ações), na mesma conversa.
    - Depois de alguns minutos parado, abre um processo novo (conversa nova), já aquecido.
    """

    def __init__(self, voz, aviso):
        self.voz, self.aviso = voz, aviso
        self.proc = None
        self.eventos = queue.Queue()
        self.trava = threading.Lock()
        self.modelo_atual = None
        self.ultimo_uso = 0.0
        self._ocupado = False
        self.cancelado = False
        self.pendente = None  # o que o Claude pediu para confirmar
        self.ao_terminar = None  # callback(resp, confirmar)
        self.ao_aprender = None  # callback(texto, ferramentas, resp)
        self.etiqueta = ""  # marca extra no pedido, ex.: "[conversa]"
        self._abrir()
        threading.Thread(target=self._vigiar, daemon=True).start()

    @property
    def ocupado(self):
        return self._ocupado

    # ------------------------------------------------------------ processo
    def _abrir(self):
        self._fechar()
        exe = achar_claude()
        if not exe:
            log("Não achei o Claude Code neste computador.")
            return
        self.modelo_atual = CFG["modelo_claude"]
        escrever_instrucoes()  # conversa nova já sabe o que está na memória
        args = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--include-partial-messages", "--safe-mode",
                "--model", self.modelo_atual, "--effort", CFG["esforco_claude"],
                "--append-system-prompt-file", str(AREA / "instrucoes.md"),
                *permissoes_claude(),
                "--permission-prompts", "none"]
        p = subprocess.Popen(args, cwd=AREA, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                             creationflags=subprocess.CREATE_NO_WINDOW)
        self.proc = p
        self.ultimo_uso = 0.0

        def ler():
            for linha in p.stdout:
                try:
                    self.eventos.put((p, json.loads(linha)))
                except ValueError:
                    pass
            self.eventos.put((p, {"type": "__fim__"}))
        threading.Thread(target=ler, daemon=True).start()

    def _fechar(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.stdin.close()
            except Exception:
                pass
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)

    def _enviar(self, obj):
        self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _vigiar(self):
        """Conversa nova depois de X s parado; reabre se o processo morrer."""
        while True:
            time.sleep(3)
            if self._ocupado:
                continue
            morto = self.proc is None or self.proc.poll() is not None
            velho = (self.ultimo_uso and time.time() - self.ultimo_uso > CFG["memoria_conversa_segundos"]
                     and not self.etiqueta)  # na conversa contínua, a memória não zera
            if morto or velho:
                with self.trava:
                    self._abrir()

    def _proximo(self, limite):
        """Próximo evento do processo atual (ignora restos de processos antigos)."""
        while True:
            resto = limite - time.time()
            if resto <= 0:
                raise TimeoutError
            p, ev = self.eventos.get(timeout=resto)
            if p is self.proc:
                return ev

    # ---------------------------------------------------------------- API
    def pedir(self, texto, falar=True, ao_resultado=None, modelo=None, mostrar=None):
        """falar=False + ao_resultado: o texto da resposta vai para a função, sem ser falado (ex.: colar no lugar).
        modelo: força um modelo. mostrar: o que aparece na ilha enquanto pensa (em vez do pedido inteiro)."""
        self._ocupado = True  # já marca ocupado, antes da thread começar
        threading.Thread(target=self._rodar, args=(texto, falar, ao_resultado, modelo, mostrar), daemon=True).start()

    def parar(self):
        if self._ocupado and self.proc:
            self.cancelado = True
            try:
                self._enviar({"type": "control_request", "request_id": f"i{time.time()}",
                              "request": {"subtype": "interrupt"}})
            except Exception:
                pass
            return True
        return False

    def _rodar(self, texto, falar=True, ao_resultado=None, modelo=None, mostrar=None):
        with self.trava:
            self._ocupado, self.cancelado = True, False
            try:
                self._executar(texto, falar, ao_resultado, modelo, mostrar)
            except Exception as e:
                log(f"Erro com o Claude: {e!r}")
                self.voz.falar("Tive um problema com o Claude.")
                self.aviso.mostrar("erro", "Erro ao falar com o Claude (veja merlin.log)", 5)
                self._abrir()
            finally:
                self._ocupado = False
                self.ultimo_uso = time.time()
                self.aviso.fixar_base(None)

    def _executar(self, texto, falar=True, ao_resultado=None, modelo_forcado=None, mostrar=None):
        if self.proc is None or self.proc.poll() is not None:
            self._abrir()
            if self.proc is None:
                self.voz.falar("Não achei o Claude Code neste computador.")
                return
        while not self.eventos.empty():  # descarta restos (respostas de interrupções etc.)
            self.eventos.get_nowait()
        t0 = time.time()
        limite = t0 + CFG["limite_claude_segundos"]
        modelo = modelo_forcado or escolher_modelo(texto, self.modelo_atual if self.ultimo_uso else None)
        if modelo != self.modelo_atual:
            self._enviar({"type": "control_request", "request_id": f"m{t0}",
                          "request": {"subtype": "set_model", "model": modelo}})
            try:
                while self._proximo(t0 + 8).get("type") != "control_response":
                    pass
                self.modelo_atual = modelo
            except (TimeoutError, queue.Empty):
                log("Troca de modelo sem resposta; seguindo com o atual")
        titulo, prog = janela_ativa()
        contexto = f"[monitor de atuação: {numero_monitor()}]"
        if titulo:
            contexto += f" [janela ativa: \"{titulo[:90]}\" ({prog})]"
        if self.etiqueta:
            contexto += f" {self.etiqueta}"
        self.aviso.fixar_base("pensando", mostrar or texto, t0)
        self.aviso.mostrar("pensando", mostrar or texto)
        self._enviar({"type": "user", "message": {"role": "user", "content": f"{contexto} {texto}"}})

        buf, falado, ferramentas = "", [], []
        viu_confirmar = False
        primeiro = None

        def emitir(frase):
            nonlocal viu_confirmar
            frase = frase.strip()
            if not frase or self.cancelado or not falar:
                return
            if re.match(r"^\W*CONFIRMAR\s*:", frase, re.I) or viu_confirmar:
                viu_confirmar = True
                return
            falado.append(frase)
            self.voz.falar_mais(frase)

        resultado = None
        try:
            while True:
                ev = self._proximo(limite)
                tp = ev.get("type")
                if tp == "__fim__":
                    raise RuntimeError("o processo do Claude fechou")
                if tp == "stream_event":
                    e = ev.get("event", {})
                    if e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                        if primeiro is None:
                            primeiro = time.time() - t0
                        buf += e["delta"]["text"]
                        # fala cada frase completa assim que ela chega
                        while True:
                            corte = next((m for m in re.finditer(r"(?<=[.!?…:])\s+|\n+", buf)
                                          if m.start() >= 25 or "\n" in m.group()), None)
                            if not corte:
                                break
                            emitir(buf[:corte.start()])
                            buf = buf[corte.end():]
                    elif e.get("type") == "content_block_stop" and buf.strip():
                        emitir(buf)
                        buf = ""
                elif tp == "assistant":
                    for bloco in ev.get("message", {}).get("content", []):
                        if bloco.get("type") == "tool_use":
                            ferramentas.append({"nome": bloco.get("name"), "entrada": bloco.get("input")})
                elif tp == "result":
                    resultado = ev
                    break
        except (TimeoutError, queue.Empty):
            self.parar()
            self.voz.falar("Demorou demais, parei.")
            self.aviso.mostrar("erro", "Tempo esgotado", 3)
            return
        if buf.strip():
            emitir(buf)
        dur = time.time() - t0
        if self.cancelado:
            log(f"Claude interrompido ({dur:.1f}s)")
            return
        resp = (resultado.get("result") or "").strip()
        if resultado.get("api_error") == "no_credential" or "Not logged in" in resp or "/login" in resp:
            self.voz.calar()
            self.voz.falar("O Claude Code não está conectado. Veja o leia-me.")
            self.aviso.mostrar("erro", "Claude Code sem login: rode o entrar-no-claude.ps1", 8)
            return
        log(f"Claude [{self.modelo_atual}] ({primeiro or 0:.1f}s até a 1ª palavra, {dur:.1f}s no total, "
            f"{resultado.get('num_turns')} passos): {resp}")
        threading.Thread(target=registrar_conversa, args=(mostrar or texto, resp), daemon=True).start()
        if ao_resultado:
            self.aviso.fixar_base(None)
            ao_resultado(resp)
            return
        m = re.search(r"CONFIRMAR:\s*(.+)", resp)
        if m:
            self.pendente = m.group(1).strip().rstrip(".")
            if not falado:
                self.voz.falar_mais(resp[:m.start()])
            self.voz.falar_mais(f"Posso {self.pendente}? Diga sim ou não.")
            self.aviso.fixar_base(None)
            self.aviso.mostrar("confirmar", f"Posso {self.pendente}?", 45)
        else:
            if not falado and resp:
                self.voz.falar_mais(resp)
            self.aviso.fixar_base(None)
            self.aviso.mostrar("resposta", resp, 5 + len(resp) // 18)
            if self.ao_aprender and not resultado.get("is_error"):
                self.ao_aprender(texto, ferramentas, resp)
        if self.ao_terminar:
            self.ao_terminar(resp, bool(m))


# ---------------------------------------------------- frase pela metade
FUNCIONAIS = {"o", "a", "os", "as", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das", "no", "na", "nos",
              "nas", "em", "num", "numa", "pra", "pro", "pras", "pros", "para", "por", "pelo", "pela", "com", "sem",
              "sobre", "e", "ou", "que", "ao", "aos", "meu", "minha", "meus", "minhas", "seu", "sua", "esse", "essa",
              "este", "esta", "aquele", "aquela", "qual", "quais", "quando", "onde", "porque", "se", "mas", "tipo"}
HESITACAO = {"hum", "hm", "hmm", "humm", "ah", "ahn", "eh", "e", "ehh", "entao", "assim", "pera", "perai", "tipo"}
VERBO_SOLTO = {"abre", "abra", "abrir", "pesquisa", "pesquise", "procura", "procure", "busca", "busque", "coloca",
               "coloque", "poe", "manda", "mande", "mostra", "mostre", "me", "quero", "qual", "quanto", "como",
               "onde", "quem", "acha", "ache", "baixa", "baixe", "escreve", "escreva", "liga"}


def so_ruido(texto):
    """Só hesitação ou um pedacinho sem sentido ("hum", "é", "1")."""
    palavras = norm(texto).split()
    return (not palavras or all(p in HESITACAO for p in palavras)
            or (len(palavras) == 1 and (len(palavras[0]) <= 2 or palavras[0].isdigit())))


def frase_incompleta(texto):
    """A frase parece cortada no meio ("abre o...", "pesquisa sobre a", "hum")?"""
    bruto = texto.strip()
    t = norm(bruto)
    palavras = t.split()
    if so_ruido(bruto):
        return True
    if bruto.endswith(("...", "…", ",", " -", "—")):
        return True
    if palavras[-1] in FUNCIONAIS or palavras[-1] in HESITACAO:
        return True
    if all(p in HESITACAO for p in palavras):
        return True
    if len(palavras) == 1 and palavras[0] in VERBO_SOLTO:
        return True
    return bool(re.search(r"\b(como e o nome|como que chama|como chama|qual e o nome|deixa eu ver|deixa eu lembrar)\s*$", t))


# ---------------------------------------------------- área de transferência
def ler_transferencia():
    import win32clipboard as cb
    for _ in range(5):
        try:
            cb.OpenClipboard()
            break
        except Exception:
            time.sleep(0.05)
    else:
        return None
    try:
        if cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT):
            return cb.GetClipboardData(cb.CF_UNICODETEXT)
        return None
    finally:
        cb.CloseClipboard()


def escrever_transferencia(texto):
    import win32clipboard as cb
    for _ in range(5):
        try:
            cb.OpenClipboard()
            break
        except Exception:
            time.sleep(0.05)
    else:
        return
    try:
        cb.EmptyClipboard()
        if texto is not None:
            cb.SetClipboardText(texto, cb.CF_UNICODETEXT)
    finally:
        cb.CloseClipboard()


def texto_selecionado():
    """Copia o que está selecionado no programa da frente (Ctrl+C) e devolve a área de transferência como estava."""
    import win32clipboard as cb
    antigo = ler_transferencia()
    seq = cb.GetClipboardSequenceNumber()
    teclas("ctrl", "c")
    fim = time.time() + 0.9
    while cb.GetClipboardSequenceNumber() == seq and time.time() < fim:
        time.sleep(0.03)
    if cb.GetClipboardSequenceNumber() == seq:
        return None  # nada foi copiado: não havia seleção
    time.sleep(0.05)
    texto = ler_transferencia()
    if antigo is not None:
        escrever_transferencia(antigo)
    return (texto or "").strip() or None


def colar_texto(texto, janela=None):
    """Cola o texto no lugar da seleção (na janela dada) e depois devolve a área de transferência."""
    if janela and user32.GetForegroundWindow() != janela:
        try:
            import win32gui
            win32gui.SetForegroundWindow(janela)
            time.sleep(0.15)
        except Exception:
            pass
    if janela and user32.GetForegroundWindow() != janela:
        escrever_transferencia(texto)  # a janela mudou: não cola em outro lugar; deixa copiado
        return False
    antigo = ler_transferencia()
    escrever_transferencia(texto)
    time.sleep(0.05)
    teclas("ctrl", "v")
    time.sleep(0.6)
    if antigo is not None:
        escrever_transferencia(antigo)
    return True


# o texto selecionado, em várias formas de dizer
ISSO = (r"(?:isso|isto|disso|disto|esse texto|este texto|desse texto|deste texto|o texto selecionado|"
        r"do texto selecionado|o que (?:esta|ta) selecionado|a selecao|da selecao|esse trecho|este trecho|"
        r"desse trecho|essa parte|dessa parte|esse paragrafo|desse paragrafo|essa frase|dessa frase)")
ACOES_SELECAO = [
    ("ler", rf"(?:le|leia|ler)(?: pra mim)? {ISSO}(?: pra mim)?(?: em voz alta)?(?P<extra>)"),
    ("resumir", rf"(?:resume|resuma|resumir|(?:faz|faca|me da) um resumo) {ISSO}(?P<extra> .*)?"),
    ("explicar", rf"(?:explica|explique|me explica)(?: pra mim)? {ISSO}(?P<extra> .*)?"),
    ("explicar", rf"o que (?:significa|quer dizer) {ISSO}(?P<extra>)"),
    ("traduzir", rf"(?:traduz|traduza|traduzir) {ISSO}(?P<extra> .*)?"),
    ("corrigir", rf"(?:corrige|corrija|corrigir|revisa|revise|revisar|arruma|arrume) {ISSO}(?P<extra> .*)?"),
    ("reescrever", rf"(?:reescreve|reescreva|melhora|melhore|reformula|reformule) {ISSO}(?P<extra> .*)?"),
    ("reescrever", rf"(?:deixa|deixe|passa|passe|coloca|coloque|poe|transforma|transforme) {ISSO}"
                   r"(?P<extra> (?:mais|menos|bem) \w+.*| (?:em|para|pra|no|na|num|numa|como) (?:um |uma )?"
                   r"(?:topicos|lista|tabela|ingles|portugues|espanhol|paragrafo|resumo|email|e mail|mensagem|"
                   r"linguagem \w+|tom \w+|formal|informal|academico|ordem \w+).*)"),
]


def acao_selecao(t):
    """("resumir", "em tópicos") se a fala pede algo sobre o texto selecionado; senão None."""
    for nome, padrao in ACOES_SELECAO:
        m = re.fullmatch(padrao, t)
        if m:
            return nome, (m.group("extra") or "").strip()
    return None


# ---------------------------------------------------- tarefas em segundo plano
PROMPT_TAREFA = """Você é o Merlin, assistente pessoal, fazendo uma tarefa em segundo plano. Hoje é {data}.

TAREFA: {pedido}

Regras:
- Pesquise o quanto precisar (WebSearch e WebFetch; Read para arquivos e PDFs do computador).
- Você não controla a tela. Se a tarefa pedir para enviar, comprar, inscrever, apagar ou mudar algo, não faça: traga as informações e diga o que falta o usuário fazer.
- Responda em português do Brasil.
- A PRIMEIRA linha da resposta deve ser "RESUMO: " seguido de uma ou duas frases curtas, para serem faladas em voz alta, com o resultado principal.
- Depois, uma linha em branco e o resultado completo em Markdown, organizado, com datas, valores, prazos e os links das fontes.
"""


class Tarefas:
    """Pedidos longos rodando num Claude separado ("pesquisa X e me avisa"); avisa quando termina."""
    PASTA = BASE / "tarefas"

    def __init__(self, merlin):
        self.m = merlin
        self.rodando = {}  # id -> {"titulo", "t0", "proc"}
        self.ultima = None  # (titulo, caminho, corpo)
        self.n = 0

    def iniciar(self, pedido):
        if len(self.rodando) >= CFG.get("tarefas_max", 3):
            return False
        self.n += 1
        tid = self.n
        titulo = pedido.strip().rstrip(".?!")
        titulo = titulo[0].upper() + titulo[1:] if titulo else "Tarefa"
        self.rodando[tid] = {"titulo": titulo, "t0": time.time(), "proc": None, "cancelada": False}
        self.m.aviso.tarefas = len(self.rodando)
        threading.Thread(target=self._rodar, args=(tid, pedido), daemon=True).start()
        return True

    def _rodar(self, tid, pedido):
        info = self.rodando[tid]
        exe = achar_claude()
        try:
            if not exe:
                raise RuntimeError("não achei o Claude Code")
            args = [exe, "-p", "--output-format", "json", "--safe-mode",
                    "--model", CFG.get("modelo_tarefas", "sonnet"), "--effort", CFG.get("esforco_tarefas", "medium"),
                    "--allowedTools", "Read", "WebSearch", "WebFetch", "--permission-prompts", "none"]
            p = subprocess.Popen(args, cwd=AREA, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                 creationflags=subprocess.CREATE_NO_WINDOW)
            info["proc"] = p
            prompt = PROMPT_TAREFA.format(data=time.strftime("%d/%m/%Y"), pedido=pedido)
            log(f"Tarefa {tid} começou: {pedido}")
            try:
                saida, _ = p.communicate(prompt, timeout=CFG.get("tarefa_limite_segundos", 900))
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                raise RuntimeError("demorou mais de 15 minutos")
            if info["cancelada"]:
                return
            try:
                res = json.loads(saida)
            except ValueError:
                raise RuntimeError("resposta ilegível do Claude")
            texto = (res.get("result") or "").strip()
            if res.get("is_error") or not texto:
                raise RuntimeError(texto[:120] or "o Claude não respondeu")
            m = re.match(r"^\s*\**RESUMO:?\**\s*(.+?)\s*(?:\n\s*\n|\Z)", texto, re.S)
            resumo = m.group(1).strip() if m else texto.split("\n")[0][:200]
            corpo = texto[m.end():].strip() if m else texto
            self.PASTA.mkdir(exist_ok=True)
            nome = re.sub(r'[<>:"/\\|?*]', "", info["titulo"])[:60].strip()
            caminho = self.PASTA / f"{time.strftime('%Y-%m-%d %Hh%M')} - {nome}.md"
            caminho.write_text(f"# {info['titulo']}\n\n**Resumo:** {resumo}\n\n{corpo}\n", encoding="utf-8")
            dur = time.time() - info["t0"]
            log(f"Tarefa {tid} pronta em {dur:.0f}s: {resumo} ({caminho.name})")
            self.ultima = (info["titulo"], caminho, corpo)
            self.rodando.pop(tid, None)
            self.m.aviso.tarefas = len(self.rodando)
            self.m.tarefa_pronta(info["titulo"], resumo)
        except Exception as e:
            self.rodando.pop(tid, None)
            self.m.aviso.tarefas = len(self.rodando)
            if not info["cancelada"]:
                log(f"Tarefa {tid} falhou: {e!r}")
                self.m.aviso.mostrar("erro", f"A tarefa falhou: {info['titulo'][:50]}", 6)
        finally:
            self.rodando.pop(tid, None)
            self.m.aviso.tarefas = len(self.rodando)

    def cancelar(self):
        n = 0
        for info in list(self.rodando.values()):
            info["cancelada"] = True
            p = info.get("proc")
            if p and p.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            n += 1
        self.rodando.clear()
        self.m.aviso.tarefas = 0
        return n

    def situacao(self):
        if not self.rodando:
            return None
        partes = []
        for info in self.rodando.values():
            minutos = int((time.time() - info["t0"]) // 60)
            quando = "agora há pouco" if minutos < 1 else f"há {minutos} minuto{'s' if minutos > 1 else ''}"
            partes.append(f"{info['titulo']}, começou {quando}")
        return "Estou trabalhando em: " + "; ".join(partes) + "."


class Avisos:
    """Avisos por conta própria, com moderação: download concluído, tempo de jogo, microfone mudo, login."""
    TEMPORARIOS = (".crdownload", ".tmp", ".part", ".partial", ".download", ".opdownload")

    def __init__(self, merlin):
        self.m = merlin
        self.cfg = {"download": True, "jogando_horas": 2, "microfone_mudo": True, **CFG.get("avisos", {})}
        self.pasta = Path.home() / "Downloads"
        self.vistos = self._arquivos()
        self.crescendo = {}
        self.jogo, self.jogo_t0, self.jogo_avisos = None, 0, 0
        self.mudo_desde, self.mudo_avisado = None, False
        threading.Thread(target=self._rodar, daemon=True).start()

    def _arquivos(self):
        try:
            return {p.name: p.stat().st_size for p in self.pasta.iterdir() if p.is_file()}
        except OSError:
            return {}

    def _ocupado(self):
        m = self.m
        return not CFG.get("avisos_ligados", True) or m.pausado or (m.escuta and m.escuta.ditado) or m.gravando or m.voz.falando or m.claude.ocupado

    def _dizer(self, texto, ilha, falar=True):
        if self.m.pausado or not CFG.get("avisos_ligados", True):
            return
        log(f"Aviso: {ilha}")
        self.m.aviso.mostrar("info", ilha, 5)
        if falar and not self._ocupado() and not self.jogo:
            self.m.voz.falar(texto)

    def _rodar(self):
        self._login()
        while True:
            time.sleep(2)
            try:
                if self.cfg.get("download"):
                    self._downloads()
                if self.cfg.get("jogando_horas"):
                    self._jogando()
                if self.cfg.get("microfone_mudo"):
                    self._microfone()
            except Exception as e:
                log(f"Avisos: {e!r}")

    def _downloads(self):
        agora = self._arquivos()
        for nome, tam in agora.items():
            if nome in self.vistos or nome.lower().endswith(self.TEMPORARIOS) or nome.startswith("~"):
                continue
            if self.crescendo.get(nome) == tam:  # tamanho parou de mudar: terminou
                self.vistos[nome] = tam
                self.crescendo.pop(nome, None)
                curto = re.sub(r"\.[^.]{1,5}$", "", nome)[:50]
                self._dizer("Download concluído.", f"Download concluído: {curto}")
            else:
                self.crescendo[nome] = tam
        for nome in list(self.vistos):
            if nome not in agora:
                self.vistos.pop(nome)

    def _jogando(self):
        try:
            import psutil
            import win32gui
            import win32process
            _, pid = win32process.GetWindowThreadProcessId(win32gui.GetForegroundWindow())
            exe = psutil.Process(pid).exe().lower()
        except Exception:
            return
        jogo = exe if ("steamapps\\common" in exe or "\\games\\" in exe or "epic games" in exe) else None
        if jogo != self.jogo:
            if jogo is None and self.jogo and time.time() - self.jogo_t0 < 300:
                return  # saiu do jogo por pouco tempo (alt+tab): continua contando
            self.jogo, self.jogo_t0, self.jogo_avisos = jogo, time.time(), 0
            return
        if jogo:
            horas = (time.time() - self.jogo_t0) / 3600
            limite = self.cfg["jogando_horas"] * (self.jogo_avisos + 1)
            if horas >= limite:
                self.jogo_avisos += 1
                h = int(limite)
                self.m.aviso.mostrar("info", f"Você está jogando há {h} hora{'s' if h > 1 else ''}", 6)
                log(f"Aviso: jogando há {h} h")
                if not self._ocupado():
                    self.m.voz.falar(f"Você está jogando há {h} hora{'s' if h > 1 else ''}.")

    def _microfone(self):
        nivel = self.m.grav.nivel
        if nivel < 0.00012:  # silêncio digital: microfone no mudo (um microfone ligado sempre tem chiado)
            self.mudo_desde = self.mudo_desde or time.time()
            if not self.mudo_avisado and time.time() - self.mudo_desde > 120:
                self.mudo_avisado = True
                self._dizer("", "O microfone parece estar no mudo", falar=False)
        else:
            self.mudo_desde, self.mudo_avisado = None, False

    def _login(self):
        vence = CFG.get("login_claude_vence", "2027-01-16")
        try:
            dias = (datetime.date.fromisoformat(vence) - datetime.date.today()).days
        except ValueError:
            return
        if dias <= 3:
            time.sleep(8)
            msg = "O login do Claude Code venceu." if dias < 0 else f"O login do Claude Code vence em {dias} dias."
            self._dizer(msg + " Rode o entrar no Claude.", msg)


class Merlin:
    def __init__(self):
        log("Carregando o Merlin...")
        self.voz = Voz()
        threading.Thread(target=carregar_apps, daemon=True).start()
        self.transcritor = Transcritor()
        self.grav = Gravador()
        self.escuta = None
        self.ditado_txt = ""  # o que já foi digitado nesta sessão de ditado
        self.ditado_ultimo = ""
        self.ponto_pendente = False
        self.pausado = False
        self.ultimo_ouvido = ""  # para "não foi isso, eu disse..."
        self.duvida = None  # texto que ele não tem certeza se ouviu certo
        self.ultimo_atalho = None
        self.conversa = False  # conversa contínua ("vamos conversar")
        self.conversa_ultima = 0.0
        self.parcial = None  # frase cortada no meio, esperando o resto ("abre o...")
        self.parcial_origem = "merlin"
        self.ultimo_pedido, self.ultimo_pedido_t, self.ultimo_pedido_origem = "", 0.0, "merlin"
        self.aviso = Ilha(nivel=lambda: self.grav.nivel if (self.grav.ativo or (
                              self.escuta and (self.escuta.ouvindo_pedido or self.escuta.ditado))) else 0.0,
                          parada_visivel=CFG.get("ilha_parada_visivel", True),
                          monitor=monitor_atual(),
                          deslocamento=CFG.get("ilha_posicao", [0, 0]),
                          ao_botao=self._botao_ilha, ao_mover=self._ilha_movida)
        self.aviso.silencioso = bool(CFG.get("modo_silencioso"))
        self.claude = Claude(self.voz, self.aviso)
        self.tarefas = Tarefas(self)
        self.fila = queue.Queue()
        self.gravando = False
        self.outra_tecla = False
        self.t_aperto = 0
        self.ultimo_esc = 0
        self.impressao = None
        try:
            self.impressao = ImpressaoVoz()
        except Exception as e:
            log(f"Impressão de voz indisponível: {e!r}")
        if CFG.get("ativacao_por_voz", True):
            try:
                self.escuta = Escuta(self.grav, self._acordou, self._pedido_por_voz, self._desistiu,
                                     pode_ouvir=lambda: not self.gravando)
                self.escuta.ao_ditado = lambda audio: self.fila.put(("DITADO", audio))
                self.escuta.falando = lambda: self.voz.falando
                self.escuta.fala_atual = lambda: self.voz.ultima
                self.escuta.ao_interromper = self._interrompido
                self.escuta.transcrever = self.transcritor.transcrever
                if self.impressao:
                    self.escuta.verificar_voz = self.impressao.verificar
            except Exception as e:
                log(f"Ativação por voz indisponível: {e!r}")
        self.claude.ao_terminar = self._seguimento
        self.claude.ao_aprender = self._aprender_atalho
        import keyboard
        keyboard.hook(self._tecla)
        threading.Thread(target=self._trabalhar, daemon=True).start()
        self.avisos = Avisos(self)
        if self.escuta and CFG.get("legenda_ao_vivo", True):
            threading.Thread(target=self._legendar, daemon=True).start()

    # ------------------------------------------------------- "Merlin"
    def _acordou(self):
        self.voz.calar()
        bip(988, 60)
        self.aviso.mostrar("ouvindo", segundos=6.5)

    def _pedido_por_voz(self, audio, ja_ativado, origem="merlin"):
        if not ja_ativado:
            self.voz.calar()
        if origem not in ("seguimento", "continuacao", "completar"):
            bip(660, 60)
        self.fila.put(("FALA", audio, origem))

    def _desistiu(self, tipo="acordou"):
        if tipo == "continuacao":
            return  # não houve continuação: o pedido segue como estava
        if tipo == "completar":  # esperou o resto da frase e não veio: faz com o que tem
            if self.parcial:
                self.fila.put(("TEXTO", self.parcial, "parcial"))
            return
        if tipo == "seguimento" and self.conversa:
            self.encerrar_conversa(falar=False, motivo="silêncio")
            return
        if tipo == "acordou":
            self.aviso.mostrar("info", "Não ouvi nenhum pedido", 2)
        else:
            self.aviso.mostrar("parada")

    def _interrompido(self, so_parar):
        """O usuário falou por cima do Merlin ("Merlin, para", "chega" ou um pedido novo)."""
        self.voz.calar()
        bip(520, 50)
        self.claude.parar()
        if so_parar:
            self.aviso.fixar_base(None)
            self.aviso.mostrar("info", "Ok, parei", 1.5)

    def _seguimento(self, resp, confirmar):
        """Depois da resposta falada, ouve por alguns segundos sem precisar dizer "Merlin"."""
        if not self.escuta or not (CFG.get("seguimento_sem_merlin", True) or self.conversa):
            return

        def esperar_fim_da_fala():
            fim = time.time() + 90
            while self.voz.falando and time.time() < fim:
                time.sleep(0.1)
            if self.voz.falando or self.pausado or self.escuta.ditado or self.gravando or self.claude.ocupado:
                return
            if self.conversa:
                restante = CFG.get("conversa_segundos", 300) - (time.time() - self.conversa_ultima)
                self.escuta.esperar("seguimento", max(10, restante))  # encerra só depois de 5 min sem falar
                self.aviso.mostrar("ouvindo", "Conversa: pode falar…", segundos=8)
                return
            seg = CFG.get("seguimento_segundos", 6) + (3 if confirmar else 0)
            if CFG.get("modo_silencioso") and resp:
                seg += min(20, len(resp) // 25)  # tempo de ler a resposta na ilha
            self.escuta.esperar("seguimento", seg)
            if not (CFG.get("modo_silencioso") and resp):  # em silêncio, deixa a resposta visível na ilha
                self.aviso.mostrar("ouvindo", "Pode continuar…", segundos=seg + 0.5)
        threading.Thread(target=esperar_fim_da_fala, daemon=True).start()

    # ------------------------------------------------------- conversa contínua
    def _conversa_comando(self, t):
        palavras = len(t.split())
        if not self.conversa and palavras <= 8 and re.search(
                r"\b(vamos|bora|vamo|quero|queria) (conversar|bater (um )?papo|trocar (uma )?ideia)\b|"
                r"\bmodo (de )?conversa\b|\bconversa comigo\b", t):
            self.iniciar_conversa()
            return True
        if self.conversa and palavras <= 6 and re.search(
                r"\b(tchau|ate mais|ate logo|ate depois|encerra(r)? (a )?conversa|fim da conversa|"
                r"acabou a conversa|chega de conversa|pode encerrar|para de conversar)\b", t):
            self.encerrar_conversa()
            return True
        return False

    def iniciar_conversa(self):
        self.conversa, self.conversa_ultima = True, time.time()
        self.claude.etiqueta = "[conversa]"
        log("Conversa contínua: começou")
        self.voz.falar("Claro, vamos conversar. Pode falar sem me chamar. Quando quiser parar, é só dizer tchau.")
        self.aviso.conversa = True
        self.aviso.mostrar("info", "Conversa: fale à vontade; \"tchau\" encerra", 4)
        self._seguimento("", False)

    def encerrar_conversa(self, falar=True, motivo=""):
        if not self.conversa:
            return
        self.conversa = False
        self.aviso.conversa = False
        self.claude.etiqueta = ""
        if self.escuta:
            self.escuta.cancelar()
        log("Conversa contínua: terminou" + (f" ({motivo})" if motivo else ""))
        if falar:
            self.voz.falar("Até mais!")
        self.aviso.mostrar("info", "Conversa encerrada" + (f" ({motivo})" if motivo else ""), 3)

    # ------------------------------------------------------- tarefas em segundo plano
    INICIO_TAREFA = [
        r"^\W*em segundo plano[\s,.:;]+(?P<p>.+)$",
        r"^\W*(?P<p>.+?)[\s,.;]+em segundo plano(?:[\s,.;]+e me avis[ae].*)?\W*$",
        r"^\W*(?P<p>.+?)[\s,.;]+e (?:depois )?me (?:avisa|avise)"
        r"(?: quando (?:terminar|acabar|estiver pronto|tiver pronto|ficar pronto|for feito|descobrir|achar))?\W*$",
        r"^\W*(?:fa[zç]a?|cria|crie|abre|abra|come[çc]a|come[çc]e) uma tarefa(?: de| para| pra)?[\s,.:;]+(?P<p>.+)$",
    ]

    def _tarefa_comando(self, texto, t):
        if re.fullmatch(r"(cancela|cancelar|cancele|para|parar|pare|esquece|esqueca) (a|as) tarefas?( em segundo plano)?", t):
            n = self.tarefas.cancelar()
            msg = "Cancelei a tarefa." if n == 1 else (f"Cancelei {n} tarefas." if n else "Não tem tarefa rodando.")
            self.voz.falar(msg)
            self.aviso.mostrar("info", msg, 3)
            return True
        if re.fullmatch(r"(como (esta|anda|vai|ta) a tarefa|e a tarefa|(o que|que) voce (esta|ta) fazendo( em segundo plano)?|"
                        r"(ja )?terminou a tarefa|tem (alguma )?tarefa (rodando|em andamento))", t):
            msg = self.tarefas.situacao() or ("Nenhuma tarefa rodando agora." + (
                " A última já terminou; diga abre o resultado." if self.tarefas.ultima else ""))
            self.voz.falar(msg)
            self.aviso.mostrar("resposta", msg, 6)
            return True
        if re.fullmatch(r"(abre|abra|abrir|mostra|mostre|me mostra) (o )?resultado( da (ultima )?tarefa)?( completo)?", t):
            if not self.tarefas.ultima:
                self.voz.falar("Ainda não tenho resultado de tarefa.")
                return True
            os.startfile(self.tarefas.ultima[1])
            self.aviso.mostrar("rapido", "Resultado aberto", 2)
            return True
        if re.fullmatch(r"(le|leia|ler) (o )?resultado( da (ultima )?tarefa)?( completo)?( pra mim)?", t):
            if not self.tarefas.ultima:
                self.voz.falar("Ainda não tenho resultado de tarefa.")
                return True
            corpo = re.sub(r"https?://\S+", "", self.tarefas.ultima[2])
            self.voz.falar(corpo[:5000], forcar=False)
            self.aviso.mostrar("resposta", self.tarefas.ultima[0], 5)
            return True
        for padrao in self.INICIO_TAREFA:
            m = re.match(padrao, texto, re.I | re.S)
            if m and len(m.group("p").split()) >= 3:
                pedido = m.group("p").strip(" ,.;:")
                if self.tarefas.iniciar(pedido):
                    log(f"Tarefa em segundo plano: {pedido}")
                    self.voz.falar("Certo, vou trabalhar nisso em segundo plano e te aviso quando terminar.")
                    self.aviso.mostrar("rapido", f"Tarefa: {pedido[:60]}", 3)
                else:
                    self.voz.falar("Já tenho tarefas demais rodando. Espere uma terminar.")
                return True
        return False

    def tarefa_pronta(self, titulo, resumo):
        """Avisa que a tarefa terminou, quando o usuário não estiver no meio de outra coisa."""
        fim = time.time() + 180
        while time.time() < fim and (self.claude.ocupado or self.voz.falando or self.gravando
                                     or (self.escuta and (self.escuta.ditado or self.escuta.trecho is not None))):
            time.sleep(0.5)
        bip(784, 60)
        self.aviso.mostrar("resposta", f"Tarefa pronta: {titulo}. {resumo} (diga \"abre o resultado\")",
                           10 + len(resumo) // 18)
        if not self.pausado:
            self.voz.falar(f"Terminei a tarefa. {resumo} Para ver tudo, diga abre o resultado.")
            self._seguimento(resumo, False)

    # ------------------------------------------------------- texto selecionado
    def _selecao_comando(self, t):
        pedido = acao_selecao(t)
        if not pedido:
            return False
        acao, extra = pedido
        janela = user32.GetForegroundWindow()
        sel = texto_selecionado()
        if not sel:
            self.voz.falar("Não achei nenhum texto selecionado.")
            self.aviso.mostrar("info", "Selecione um texto antes", 3)
            return True
        log(f"Texto selecionado ({len(sel)} caracteres) para {acao} {extra}".rstrip())
        curto = sel if len(sel) <= 15000 else sel[:15000] + "\n[...texto cortado...]"
        if acao == "ler":
            if CFG.get("modo_silencioso"):
                self.aviso.mostrar("info", "Estou no modo silencioso: não posso ler em voz alta", 4)
            else:
                self.voz.falar(curto[:8000])
                self.aviso.mostrar("rapido", f"Lendo {len(sel)} caracteres", 2)
            return True
        if self.claude.ocupado:
            self.voz.falar("Ainda estou no pedido anterior.")
            return True
        bloco = f'\n\nTEXTO SELECIONADO:\n"""\n{curto}\n"""'
        so_texto = ("Escreva o texto final entre <texto> e </texto>, sem nada fora dessas marcas: sem introdução, "
                    "sem comentários, sem aspas em volta. Mantenha as quebras de linha e o idioma, exceto se for tradução.")
        colar = acao in ("corrigir", "reescrever") or (acao == "traduzir" and re.search(
            r"\b(cola|cole|substitui|substitua|troca|troque|no lugar|aqui)\b", extra))
        if acao == "resumir":
            prompt = f"Resuma o texto selecionado abaixo em 2 a 4 frases, para ser falado. {extra}".strip() + bloco
            self.claude.pedir(prompt, modelo=CFG.get("modelo_rapido", "haiku"), mostrar="Resumindo o texto selecionado")
        elif acao == "explicar":
            prompt = f"Explique de forma simples e curta, para ser falado, o texto selecionado abaixo. {extra}".strip() + bloco
            self.claude.pedir(prompt, modelo=CFG.get("modelo_rapido", "haiku"), mostrar="Explicando o texto selecionado")
        elif acao == "traduzir" and not colar:
            alvo = re.search(r"\b(?:para|pro|pra|em) (?:o )?(\w+)", extra)
            idioma = alvo.group(1) if alvo else "português (se já estiver em português, para o inglês)"
            prompt = (f"Traduza o texto selecionado abaixo para {idioma}. Responda só com a tradução." + bloco)

            def traduzido(resp):
                escrever_transferencia(resp)
                self.voz.falar(resp[:3000])
                self.aviso.mostrar("resposta", resp + "  (copiado: Ctrl+V cola)", 8 + len(resp) // 18)
            self.claude.pedir(prompt, falar=False, ao_resultado=traduzido,
                              modelo=CFG.get("modelo_rapido", "haiku"), mostrar="Traduzindo o texto selecionado")
        else:
            if acao == "corrigir":
                prompt = "Corrija ortografia, gramática e pontuação do texto selecionado abaixo, sem mudar o estilo nem o sentido."
                modelo, mostra, feito = CFG.get("modelo_rapido", "haiku"), "Corrigindo o texto selecionado", "Corrigido"
            elif acao == "traduzir":
                alvo = re.search(r"\b(?:para|pro|pra|em) (?:o )?(\w+)", extra)
                prompt = f"Traduza o texto selecionado abaixo para {alvo.group(1) if alvo else 'inglês'}."
                modelo, mostra, feito = CFG.get("modelo_rapido", "haiku"), "Traduzindo o texto selecionado", "Traduzido"
            else:
                prompt = f"Reescreva o texto selecionado abaixo {extra or 'de forma mais clara e fluida'}."
                modelo, mostra, feito = CFG.get("modelo_claude", "sonnet"), "Reescrevendo o texto selecionado", "Reescrito"
            prompt += " " + so_texto + bloco

            def colocar(resp):
                m = re.search(r"<texto>\s*(.*?)\s*(?:</texto>|$)", resp, re.S)
                resp = m.group(1) if m else resp
                resp = re.sub(r"^```\w*\n|\n```$", "", resp.strip())
                if resp[:1] in "\"“" and resp[-1:] in "\"”" and not sel.startswith(("\"", "“")):
                    resp = resp[1:-1]
                if not resp:
                    self.aviso.mostrar("erro", "Não veio texto de volta", 3)
                    return
                if colar_texto(resp, janela):
                    log(f"{feito} e colado ({len(resp)} caracteres)")
                    self.voz.falar("Pronto.")
                    self.aviso.mostrar("rapido", f"{feito} e colado no lugar (Ctrl+Z desfaz)", 4)
                else:
                    log(f"{feito}, mas a janela mudou: deixei copiado")
                    self.voz.falar("Pronto, mas você mudou de janela. Deixei copiado; é só colar.")
                    self.aviso.mostrar("info", f"{feito} e copiado: cole com Ctrl+V", 5)
            self.claude.pedir(prompt, falar=False, ao_resultado=colocar, modelo=modelo, mostrar=mostra)
        return True

    # ------------------------------------------------------- legenda ao vivo
    def _legendar(self):
        """Enquanto a pessoa fala (Ctrl, depois do "Merlin" ou no ditado), mostra na ilha o que está ouvindo."""
        import numpy as np
        ultimo_tam, ultimo_txt = 0, ""
        while True:
            time.sleep(0.6)
            try:
                if self.gravando:
                    frames = list(self.grav.frames)
                    audio = np.concatenate(frames) if frames else None
                else:
                    audio = self.escuta.trecho_atual()
                if audio is None or len(audio) < 16000 * 0.7:
                    ultimo_tam, ultimo_txt = 0, ""
                    continue
                if len(audio) - ultimo_tam < 16000 * 0.4 or float(np.abs(audio).max()) < 0.01:
                    continue
                ultimo_tam = len(audio)
                txt = self.escuta.rascunho(audio[-16000 * 10:])
                if not txt or txt == ultimo_txt or norm(txt) in Transcritor.ALUCINACOES:
                    continue
                ultimo_txt = txt
                if self.gravando or self.escuta.trecho is not None:
                    self.aviso.legenda(txt)
            except Exception as e:
                log(f"Legenda: {e!r}")
                time.sleep(2)

    # ------------------------------------------------------- ilha: botões e posição
    def _botao_ilha(self, nome):
        """Clique num botão da ilha (roda na thread da ilha: o que demora vai para outra thread)."""
        log(f"Botão da ilha: {nome}")
        if nome == "cancelar":
            if self.escuta:
                self.escuta.cancelar()
            if self.claude.ocupado or self.voz.falando or (self.escuta and self.escuta.ditado):
                threading.Thread(target=self._parar_tudo, daemon=True).start()
            else:
                self.encerrar_conversa(falar=False)
                self.aviso.fixar_base(None)
                self.aviso.mostrar("parada")
        elif nome == "falar":
            if self.pausado:
                self.alternar_pausa()
            if self.escuta:
                self.escuta.esperar("acordou", 6)
                self._acordou()
            else:
                self.aviso.mostrar("info", "Segure o Ctrl direito e fale", 3)
        elif nome == "repetir":
            ultima = self.voz.ultima or "Ainda não falei nada."
            self.voz.falar(ultima)
            self.aviso.mostrar("resposta", ultima, 5)
        elif nome == "ditado":
            if self.escuta and self.escuta.ditado:
                threading.Thread(target=self.desligar_ditado, daemon=True).start()
            elif not self.pausado:
                threading.Thread(target=self.ligar_ditado, daemon=True).start()
        elif nome in ("pausar", "retomar"):
            self.alternar_pausa()
        elif nome in ("silencio", "falar_alto"):
            self.alternar_silencio()
        elif nome == "monitor":
            total = len(monitores())
            n = numero_monitor() % total + 1
            mudar_monitor(str(n))
            self.aviso.ir_para_monitor(monitor_atual())
            self.aviso.mostrar("rapido", f"Monitor {n}", 2)

    def alternar_silencio(self, ligar=None):
        """Modo silencioso: responde só na ilha, sem voz e sem bipes (aula, chamada, alguém dormindo)."""
        ligar = (not CFG.get("modo_silencioso")) if ligar is None else ligar
        if ligar:
            self.voz.calar()
        CFG["modo_silencioso"] = ligar
        salvar_config("modo_silencioso")
        self.aviso.silencioso = ligar
        log("Modo silencioso " + ("ligado" if ligar else "desligado"))
        self.aviso.mostrar("info", "Modo silencioso: respondo só aqui" if ligar else "Voltei a falar", 3)
        if not ligar:
            self.voz.falar("Voltei a falar.")

    def _ilha_movida(self, desloc):
        CFG["ilha_posicao"] = list(desloc)
        salvar_config("ilha_posicao")

    def alternar_pausa(self):
        self.pausado = not self.pausado
        self.aviso.pausado = self.pausado
        if self.escuta:
            self.escuta.pausada = self.pausado
            if self.pausado and self.escuta.ditado:
                threading.Thread(target=self.desligar_ditado, daemon=True).start()
        icone = getattr(self, "icone", None)
        if icone:
            icone.icon = self.img_cinza if self.pausado else self.img_icone
            icone.title = "Merlin (pausado)" if self.pausado else "Merlin"
        self.aviso.mostrar("info", "Merlin pausado: não estou ouvindo" if self.pausado else "Merlin ligado", 3)
        log("Pausado" if self.pausado else "Retomado")

    def _soltou_tecla(self):
        audio = self.grav.parar()
        bip(660, 60)
        self.fila.put(("FALA", audio, "ctrl"))

    # ------------------------------------------------------- atalhos aprendidos
    def _aprender_atalho(self, texto, ferramentas, resp):
        """Pedido que o Claude resolveu só abrindo/focando/movendo coisas: na 2ª vez igual, vira atalho."""
        cmds = comandos_repetiveis(ferramentas)
        chave = chave_pedido(texto)
        if not cmds or not chave or len(chave.split()) > 12:
            return
        d = carregar_aprendidos()
        assinatura = json.dumps(cmds, ensure_ascii=False)
        visto = d["vistos"].get(chave)
        if visto and visto["assinatura"] == assinatura:
            d["atalhos"][chave] = {"comandos": cmds, "resposta": resp, "criado": time.strftime("%Y-%m-%d %H:%M")}
            d["vistos"].pop(chave, None)
            log(f"Atalho aprendido: {chave!r} -> {cmds}")
            self.aviso.mostrar("rapido", f"Aprendi: \"{chave}\" agora é instantâneo", 4)
        else:
            d["vistos"][chave] = {"assinatura": assinatura, "vezes": 1}
        salvar_aprendidos(d)

    def _usar_atalho(self, t):
        d = carregar_aprendidos()
        a = d["atalhos"].get(chave_pedido(t))
        if not a:
            return False
        anterior = user32.GetForegroundWindow()
        for c in a["comandos"]:
            subprocess.Popen(["powershell", "-NoProfile", "-Command", c], cwd=AREA,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=levar_nova_janela, args=(anterior,), daemon=True).start()
        self.ultimo_atalho = chave_pedido(t)
        resp = a.get("resposta") or "Pronto."
        if len(resp) > 90:
            resp = "Pronto."
        self.voz.falar(resp)
        self.aviso.mostrar("rapido", resp, 3)
        return True

    # ------------------------------------------------------- correções
    _DEPOIS = r"[,.!]?\s*(?:eu (?:disse|falei)|era|[ée]|o certo [ée])?[,:]?\s+(.+)$"
    CORRECAO = [
        r"^\W*n[ãa]o foi isso" + _DEPOIS,
        r"^\W*(?:t[áa] errado|errado|voc[êe] entendeu errado|entendeu errado)" + _DEPOIS,
        r"^\W*(?:n[ãa]o[,.!]?\s*)?eu (?:disse|falei)[,:]?\s+(.+)$",
        r"^\W*n[ãa]o[,.!]\s*(?:era|o certo [ée])[,:]?\s+(.+)$",
    ]

    @staticmethod
    def _encaixar_correcao(anterior, certo):
        """ "Não, eu disse Stardew Valley": troca só o pedaço errado da frase anterior."""
        a, c = anterior.rstrip(".?!").split(), certo.rstrip(".?!").split()
        if not a or len(c) >= len(a) * 0.7 or re.match(PALAVRAS_ACAO, norm(certo)):
            return certo  # já é o pedido inteiro
        k, cn = len(c), norm(certo)
        melhor, onde = 0.0, None
        for tam in range(max(1, k - 1), k + 2):
            for i in range(0, len(a) - tam + 1):
                r = difflib.SequenceMatcher(a=norm(" ".join(a[i:i + tam])), b=cn).ratio()
                if r > melhor:
                    melhor, onde = r, (i, tam)
        if not onde or melhor < 0.35:
            return certo
        i, tam = onde
        return " ".join(a[:i] + c + a[i + tam:]) + "."

    def _aprender_correcao(self, errado, certo):
        """Compara o que ele ouviu com o que era, palavra por palavra, e guarda as trocas."""
        a, b = errado.rstrip(".?!").split(), certo.rstrip(".?!").split()
        sm = difflib.SequenceMatcher(a=[norm(x) for x in a], b=[norm(x) for x in b])
        trocas = []
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "replace" and 0 < i2 - i1 <= 3 and 0 < j2 - j1 <= 3:
                w = " ".join(a[i1:i2]).strip(",.;:!?")
                c = " ".join(b[j1:j2]).strip(",.;:!?")
                # só nomes próprios e siglas: trocar palavras comuns ("abri" -> "abre") estragaria outras frases
                if norm(w) != norm(c) and len(norm(w)) > 3 and re.search(r"[A-ZÀ-Ý0-9]", c):
                    trocas.append((w.lower(), c))
        if trocas:
            v = self.transcritor.vocab()
            for w, c in trocas:
                v["correcoes"][w] = c
                if c not in v["palavras"] and len(c) > 2:
                    v["palavras"].append(c)
            self.transcritor.salvar_vocab()
        return trocas

    # ------------------------------------------------------- impressão de voz
    FRASES_VOZ = ["Merlin, abre o Spotify e toca alguma coisa tranquila.",
                  "Hoje eu tenho um compromisso à tarde e preciso revisar o trabalho.",
                  "Quanto paga a bolsa desse edital e qual é o prazo de inscrição?",
                  "Pesquisa no Google a previsão do tempo para amanhã.",
                  "Muda para o outro monitor e abre a pasta de documentos.",
                  "Merlin, para. Agora me diz que horas são, por favor."]

    def aprender_voz(self):
        if not self.impressao:
            self.voz.falar("A impressão de voz não está disponível.")
            return
        estava = self.escuta.pausada if self.escuta else False
        if self.escuta:
            self.escuta.pausada = True
        try:
            self.voz.falar("Vou aprender sua voz. Leia em voz alta cada frase que aparecer na ilha, depois do bipe.")
            self._esperar_fala()
            novas = 0
            for i, frase in enumerate(self.FRASES_VOZ, 1):
                self.aviso.mostrar("resposta", f"{i}/{len(self.FRASES_VOZ)}: {frase}", 7)
                time.sleep(0.6)
                bip(988, 60)
                self.grav.iniciar()
                time.sleep(max(3.5, len(frase) / 13))
                audio = self.grav.parar()
                novas += self.impressao.adicionar(audio, salvar=False)
            self.impressao.np.save(self.impressao.ARQ, self.impressao.np.array(self.impressao.amostras))
            log(f"Impressão de voz: {novas} amostras novas, {len(self.impressao.amostras)} no total")
            if novas >= 3:
                self.voz.falar("Pronto, aprendi sua voz. Agora só atendo você.")
                self.aviso.mostrar("rapido", "Voz aprendida", 3)
            else:
                self.voz.falar("Não consegui ouvir bem. Confira o microfone e tente de novo.")
                self.aviso.mostrar("erro", "Poucas amostras de voz", 3)
        finally:
            if self.escuta:
                self.escuta.pausada = estava

    def _esperar_fala(self, maximo=20):
        fim = time.time() + maximo
        time.sleep(0.3)
        while self.voz.falando and time.time() < fim:
            time.sleep(0.1)

    # roda na thread do teclado: só anota e devolve rápido
    def _tecla(self, e):
        nome = (e.name or "").lower()
        alvo = CFG["tecla_falar"]
        if self.pausado:
            return
        if nome == alvo:
            if e.event_type == "down" and not self.gravando:
                self.gravando, self.outra_tecla, self.t_aperto = True, False, time.time()
                if self.escuta:
                    self.escuta.cancelar()
                self.grav.iniciar()
                self.voz.calar()
                bip(988, 60)
                self.aviso.mostrar("ouvindo")
            elif e.event_type == "up" and self.gravando:
                self.gravando = False
                dur = time.time() - self.t_aperto
                if self.outra_tecla or dur < 0.4:
                    self.grav.parar()
                    self.aviso.mostrar("parada")
                    return
                # continua gravando 0,35 s depois de soltar, para não cortar o fim da frase
                threading.Timer(0.35, self._soltou_tecla).start()
        elif e.event_type == "down":
            if self.gravando:
                self.outra_tecla = True  # era um atalho (Ctrl+C etc.), não fala
            if nome == "esc":
                agora = time.time()
                if agora - self.ultimo_esc < 0.6:
                    self.fila.put("PARAR")
                self.ultimo_esc = agora

    def _trabalhar(self):
        while True:
            item = self.fila.get()
            try:
                if isinstance(item, tuple) and item[0] == "DITADO":
                    self._ditar(item[1])
                elif isinstance(item, tuple) and item[0] in ("FALA", "TEXTO"):
                    if item[0] == "FALA":
                        self._processar(item[1], item[2])
                    else:
                        self._processar(None, item[2], texto_pronto=item[1])
                    if self.conversa and not self.claude.ocupado and not self.parcial:
                        self._seguimento("", False)  # comando rápido no meio da conversa: continua ouvindo
                elif isinstance(item, str):
                    self._parar_tudo()
                else:
                    self._processar(item)
            except Exception as ex:
                log(f"Erro: {ex!r}")
                self.aviso.mostrar("erro", f"Erro: {ex}", 5)

    # ------------------------------------------------------- modo ditado
    FIM_DITADO = (r"\b(?:encerr\w*|deslig\w*|para|parar|pare|sai|sair|termin\w*|fech\w*|finaliz\w*|acab\w*|fim)"
                  r"(?: (?:o|do|com o|com|de|a))? (?:modo )?(?:de )?ditado\b")

    def ligar_ditado(self):
        if not self.escuta:
            self.voz.falar("O modo ditado precisa da ativação por voz ligada no config.")
            return
        self.ditado_txt, self.ditado_ultimo, self.ponto_pendente = "", "", False
        self.ditado_t0 = time.time()
        self.escuta.cancelar()
        self.escuta.ditado = True
        bip(784, 70)
        time.sleep(0.09)
        bip(1046, 90)
        self.aviso.fixar_base("ditado", "Pode falar. Para sair, diga \"encerrar ditado\".", self.ditado_t0)
        self.aviso.mostrar("ditado", "Pode falar. Para sair, diga \"encerrar ditado\".")
        log("Modo ditado ligado")

    def desligar_ditado(self):
        if self.escuta:
            self.escuta.ditado = False
        if self.ponto_pendente:
            digitar(".")
            self.ditado_txt += "."
            self.ponto_pendente = False
        self.aviso.fixar_base(None)
        bip(1046, 70)
        time.sleep(0.09)
        bip(784, 90)
        self.aviso.mostrar("rapido", "Ditado encerrado", 2)
        log(f"Modo ditado desligado ({len(self.ditado_txt)} caracteres digitados)")

    def _ditar(self, audio):
        if not (self.escuta and self.escuta.ditado):
            return
        texto = self.transcritor.transcrever(audio, dica=self.ditado_txt[-220:] or "")
        if not texto:
            return
        t = norm(texto)
        fim = re.search(self.FIM_DITADO, t)
        if fim:  # digita o que veio antes de "encerrar ditado" e sai
            n = len(t[:fim.start()].split())
            texto = " ".join(texto.split()[:n]).rstrip(" ,;")
            t = norm(texto)
        if t in ("nova linha", "proxima linha", "pula linha", "pular linha", "enter"):
            self._digitar_ditado("\n", juntar=False)
        elif t in ("novo paragrafo", "proximo paragrafo", "pula paragrafo"):
            self._digitar_ditado("\n\n", juntar=False)
        elif re.fullmatch(r"(apaga|apagar|desfaz|desfazer)( isso| a ultima frase| o ultimo trecho| ultima frase)?", t):
            if self.ditado_ultimo:
                teclas("backspace", vezes=len(self.ditado_ultimo))
                self.ditado_txt = self.ditado_txt[: -len(self.ditado_ultimo)]
                self.ditado_ultimo = ""
                self.ponto_pendente = False
                self.aviso.mostrar("ditado", "(apagado)")
        elif texto:
            primeira = t.split()[0] if t else ""
            if self.ponto_pendente and primeira in self.CONTINUA:
                # pausa no meio da frase: o Whisper pôs ponto, mas a fala continuou ("..., e assisti")
                self.ponto_pendente = False
                texto = texto[0].lower() + texto[1:]
            elif not self.ditado_txt or self.ditado_txt.endswith("\n") or self.ponto_pendente:
                texto = texto[0].upper() + texto[1:]
            self._digitar_ditado(texto)
        if fim:
            self.desligar_ditado()

    # palavras que, logo depois de uma pausa, indicam que a frase continuou
    CONTINUA = {"e", "mas", "que", "porque", "pois", "ou", "nem", "porem", "enquanto", "embora",
                "de", "do", "da", "dos", "das", "com", "sem", "pra", "para", "pelo", "pela", "ao", "aos"}

    def _digitar_ditado(self, texto, juntar=True):
        pendente = "." if (self.ponto_pendente and juntar) else ""
        if not juntar and self.ponto_pendente:
            pendente = "."
        self.ponto_pendente = False
        if juntar and re.search(r"[^.]\.$", texto):  # segura o ponto final até ver a próxima fala
            texto = texto[:-1]
            self.ponto_pendente = True
        sep = " " if (juntar and self.ditado_txt and not self.ditado_txt.endswith("\n")) else ""
        trecho = pendente + sep + texto
        digitar(trecho)
        self.ditado_txt += trecho
        self.ditado_ultimo = trecho
        mostra = texto.strip() or "(nova linha)"
        self.aviso.fixar_base("ditado", mostra, self.ditado_t0)
        self.aviso.mostrar("ditado", mostra)

    def _parar_tudo(self):
        if self.escuta and self.escuta.ditado:
            self.desligar_ditado()
        self.encerrar_conversa(falar=False)
        self.voz.calar()
        parou = self.claude.parar()
        self.claude.pendente = None
        self.aviso.fixar_base(None)
        self.aviso.mostrar("erro", "Parado", 2)
        log("Parado pelo usuário" + (" (Claude interrompido)" if parou else ""))

    def _juntar_continuacao(self, novo, origem):
        """A pessoa fez uma pausa e continuou a frase. Devolve (texto completo, origem) ou (None, None) para ignorar."""
        parcial, self.parcial = self.parcial, None
        recente = time.time() - self.ultimo_pedido_t < 15
        base = parcial or (self.ultimo_pedido if recente else "")
        base_origem = self.parcial_origem if parcial else self.ultimo_pedido_origem
        if not novo:
            return (parcial, base_origem) if parcial else (None, None)
        if re.match(r"^\W*(?:ei |ok |oi )?\W*m[eé]rli[nm]\b", novo, re.I):
            return novo, "merlin"  # chamou o Merlin de novo: é um pedido novo
        if self.escuta and self.escuta._e_eco(norm(novo)):
            log(f"Continuação ignorada (eco): {novo}")
            return (parcial, base_origem) if parcial else (None, None)
        if not base:
            return novo, origem
        if not parcial:
            # o pedido já tinha ido: "valeu/ok" não é continuação; o resto completa e refaz o pedido
            if re.fullmatch(r"(obrigad[oa]|valeu|ok|ta bom|beleza|certo|isso|show)( merlin)?", norm(novo)):
                return None, None
            self.voz.calar()
            if self.claude.ocupado:
                self.claude.parar()
                fim = time.time() + 4
                while self.claude.ocupado and time.time() < fim:
                    time.sleep(0.1)
        if so_ruido(base):  # antes da pausa só tinha "hum": vale só o que veio depois
            return novo, base_origem
        junto = re.sub(r"(\w)-(o|a|os|as|lo|la)\b", r"\1 \2", base).rstrip(" .…,;-—")  # "abre-o" -> "abre o"
        if novo[:1].isupper() and norm(novo.split()[0]) in FUNCIONAIS | HESITACAO:
            novo = novo[0].lower() + novo[1:]  # "Pesquisa sobre" + "A história" vira "a história"; "Stardew" fica
        junto = f"{junto} {novo}".strip()
        log(f"Continuação: {base!r} + {novo!r}")
        return junto, base_origem

    def _processar(self, audio, origem="ctrl", texto_pronto=None):
        t0 = time.time()
        if texto_pronto is None:
            self.aviso.mostrar("entendendo")
            texto = self.transcritor.transcrever(audio)
        else:  # a frase pela metade que esperou o resto e não veio
            texto, self.parcial = texto_pronto, None
            self.transcritor.confianca = 1.0
            import numpy as np
            audio = np.zeros(1600, dtype="float32")
            if so_ruido(texto):
                self.aviso.mostrar("info", "Não ouvi o pedido", 2)
                return
            origem = self.parcial_origem
        t1 = time.time()
        if origem in ("continuacao", "completar"):
            texto, origem = self._juntar_continuacao(texto, origem)
            if not texto:
                return
        elif origem != "ctrl" and not texto and self.escuta and float(abs(audio).max() if len(audio) else 0) >= 0.01:
            # só "hum", "é..." ou barulho: em vez de "não entendi", continua esperando o pedido
            log("Nada claro na fala; esperando o pedido")
            if origem == "seguimento" and not self.conversa:
                self.aviso.mostrar("parada")
                return
            self.escuta.esperar("seguimento" if self.conversa else "acordou", 6)
            if not self.conversa:
                self.aviso.mostrar("ouvindo", "Pode falar…", 6.5)
            return
        if origem == "seguimento" and self.conversa:
            # na conversa, barulho e "aham/ok" só mantêm a escuta aberta (até 5 min sem fala de verdade)
            if not texto or re.fullmatch(r"(ok|aham|uhum|hum|ta|ta bom|beleza|certo|sei|entendi)", norm(texto)):
                if time.time() - self.conversa_ultima > CFG.get("conversa_segundos", 300):
                    self.encerrar_conversa(falar=False, motivo="silêncio")
                else:
                    self._seguimento("", False)
                return
            self.conversa_ultima = time.time()
        elif origem == "seguimento" and (not texto or (not self.claude.pendente and not self.duvida and re.fullmatch(
                r"(obrigad[oa]|valeu|ta bom|beleza|ok|certo|nada|nao|nao obrigad[oa]|era isso|so isso|show)( merlin)?",
                norm(texto)))):
            self.aviso.mostrar("parada")  # fim da conversa (ou só barulho): não diz nada
            return
        if not texto:
            pico = float(abs(audio).max()) if len(audio) else 0
            log(f"Não entendi (áudio {len(audio) / 16000:.1f}s, pico {pico:.3f}, {t1 - t0:.2f}s)")
            if pico < 0.01 and len(audio) > 16000 * 0.8:
                self.aviso.mostrar("erro", "Microfone sem som: confira o mudo do headset", 5)
            else:
                self.aviso.mostrar("info", "Não entendi", 2)
            return
        t = norm(texto)
        t = re.sub(r"^" + Escuta.NOMES + r"\s*", "", t).strip()
        texto = re.sub(r"^\W*(?:ei |ok |oi )?\W*m[eé]rli[nm]\W*", "", texto, flags=re.I).strip() or texto
        log(f"Ouvi ({t1 - t0:.2f}s, áudio {len(audio) / 16000:.1f}s, pico {float(abs(audio).max()):.3f}, "
            f"confiança {self.transcritor.confianca:.2f}): {texto}")
        if origem == "ctrl" and self.impressao:  # quem segura o Ctrl é o usuário: reforça o perfil de voz
            threading.Thread(target=self.impressao.adicionar, args=(audio,), daemon=True).start()

        if not t and origem != "ctrl" and self.escuta:  # disse só "Merlin"
            self.escuta.esperar("acordou", 6)
            self._acordou()
            return
        # frase cortada no meio ("abre o...", "pesquisa sobre a", "hum"): espera o resto antes de agir
        if (origem != "ctrl" and texto_pronto is None and self.escuta and CFG.get("esperar_frase_completa", True)
                and not self.escuta.ditado and frase_incompleta(texto)):
            self.parcial, self.parcial_origem = texto, origem
            seg = CFG.get("espera_completar", 6)
            self.escuta.esperar("completar", seg)
            log(f"Frase pela metade, esperando o resto: {texto}")
            self.aviso.mostrar("ouvindo", texto.rstrip(" .…,") + " …", seg + 0.5)
            return
        self.ultimo_pedido, self.ultimo_pedido_t, self.ultimo_pedido_origem = texto, time.time(), origem

        if re.search(r"\b(aprende|aprenda|aprender|grava|grave|reconhece|reconheca|cadastra|cadastre)( a)? (minha|a minha) voz\b", t):
            self.aprender_voz()
            return
        if self.impressao and re.search(r"\b(esquece|esqueca|apaga|apague)( a)? (minha|a minha) voz\b", t):
            self.impressao.apagar()
            self.voz.falar("Pronto, esqueci sua voz. Agora atendo qualquer voz.")
            return

        # "não foi isso, eu disse ...": aprende a correção e faz o pedido certo
        m = next(filter(None, (re.match(p, texto, re.I) for p in self.CORRECAO)), None)
        if m and self.ultimo_ouvido:
            certo = self._encaixar_correcao(self.ultimo_ouvido, m.group(1).strip())
            aprendidas = self._aprender_correcao(self.ultimo_ouvido, certo)
            log(f"Correção: {self.ultimo_ouvido!r} -> {certo!r} (aprendi: {aprendidas})")
            self.aviso.mostrar("rapido", "Anotado: " + (", ".join(f"{a} → {b}" for a, b in aprendidas) or certo), 3)
            texto, t = certo, norm(certo)
        self.ultimo_ouvido = texto

        # confirmação quando ele não tem certeza do que ouviu
        if self.duvida:
            duvida, self.duvida = self.duvida, None
            if re.match(r"^(sim|isso|isso mesmo|exato|e isso|pode|correto|certo)\b", t):
                texto, t = duvida, norm(duvida)
                log(f"Confirmado: {texto}")
            elif re.match(r"^(nao|errado|negativo)\b", t) and len(t.split()) <= 2:
                self.voz.falar("Então repete, por favor.")
                self._seguimento("", False)
                return
        elif (self.transcritor.confianca < CFG.get("limiar_confianca", 0.55) and origem != "seguimento"
              and not re.fullmatch(r"(para|pare|chega|cancela|silencio)( tudo)?", t)):
            self.duvida = texto
            log(f"Na dúvida (confiança {self.transcritor.confianca:.2f}): {texto}")
            self.voz.falar(f"Você disse: {texto.rstrip('.?!')}?")
            self.aviso.mostrar("confirmar", f"Você disse: \"{texto.rstrip('.')}\"?", 9)
            self._seguimento("", True)
            return

        if self.escuta and self.escuta.ditado:
            if re.search(self.FIM_DITADO, t) or re.fullmatch(r"(para|pare|parar|chega)( tudo)?", t):
                self.desligar_ditado()
                return
        elif not re.search(self.FIM_DITADO, t) and len(t.split()) <= 7 and (
                re.search(r"\bmodo (?:de )?ditado\b", t) or re.fullmatch(
                    r"(?:(?:liga|ligar|ativa|ativar|comeca|comecar|inicia|iniciar|entra|entrar)(?: o| no)? )?ditado"
                    r"|(?:vamos|quero|vou) ditar", t)):
            self.ligar_ditado()
            return
        if re.fullmatch(r"(para|pare|parar|cancela|cancelar|chega|silencio|cala a boca|esquece)( tudo)?", t):
            self._parar_tudo()
            return
        m = re.search(r"\bmonitor (1|2|um|dois|principal|secundario|da esquerda|da direita|de cima)\b", t) \
            or re.search(r"\b(?:outro|outra) (?:monitor|tela)\b", t)
        if m and re.search(r"\b(muda|mude|troca|troque|passa|passe|vai|va|usa|use|trabalha|fica|move|mova)\b", t) \
                and len(t.split()) <= 9:
            n = mudar_monitor(m.group(1) if m.lastindex else "outro")
            self.aviso.ir_para_monitor(monitor_atual())
            self.voz.falar(f"Certo, agora trabalho no monitor {n}.")
            self.aviso.mostrar("rapido", f"Monitor {n}", 2)
            return
        if re.fullmatch(r"(desliga|desligar|fecha o merlin|encerra|encerrar)( merlin)?", t):
            self.voz.falar("Até mais.")
            time.sleep(1.5)
            if getattr(self, "icone", None):
                self.icone.stop()
            os._exit(0)
        if self.escuta and re.fullmatch(r"(para de me ouvir|desliga a escuta|desativa a escuta)", t):
            self.escuta.ligada = False
            self.voz.falar("Certo. Agora só ouço quando você segurar o Ctrl direito.")
            self.aviso.mostrar("info", "Ativação por voz desligada", 3)
            return
        if self.escuta and re.fullmatch(r"(pode me ouvir|liga a escuta|ativa a escuta|volta a ouvir)", t):
            self.escuta.ligada = True
            self.voz.falar("Certo, pode me chamar de novo.")
            self.aviso.mostrar("info", "Ativação por voz ligada", 3)
            return
        if re.fullmatch(r"(repete|repita|o que voce disse)", t):
            self.voz.falar(self.voz.ultima or "Ainda não falei nada.")
            self.aviso.mostrar("resposta", self.voz.ultima or "Ainda não falei nada.", 5)
            return

        if self.claude.pendente:
            if re.match(r"^(sim|pode|pode sim|confirmo|confirma|faz|faca|manda|isso|ok)\b", t):
                acao = self.claude.pendente
                self.claude.pendente = None
                self.claude.pedir(f"Sim, confirmo: pode {acao}.")
                return
            if re.match(r"^(nao|cancela|deixa|nem)\b", t):
                self.claude.pendente = None
                self.voz.falar("Certo, não fiz.")
                self.aviso.mostrar("info", "Cancelado", 2)
                return
            self.claude.pendente = None  # pedido novo: esquece a confirmação

        if self._conversa_comando(t):
            return
        if self._tarefa_comando(texto, t):
            return
        if self._selecao_comando(t):
            return

        fala = comando_rapido(t)
        if fala is not None:
            log(f"Comando rápido em {time.time() - t0:.2f}s")
            if fala:
                self.voz.falar(fala)
                self.aviso.mostrar("resposta", fala, 3)
            else:
                self.aviso.mostrar("rapido", texto.rstrip("."), 2)
            return

        if (re.fullmatch(r"(desliga|desativa|sai do|sair do|tira o|tira do|encerra) (o )?modo (silencioso|silencio)", t)
                or re.fullmatch(r"(pode|podes|ja pode) (voltar a )?falar( de novo)?|volta a falar|(pode )?fala(r)? (alto|normal)|"
                                r"modo normal|liga a voz", t)):
            self.alternar_silencio(False)
            return
        if (re.fullmatch(r"((liga|ativa|entra no|entra em|coloca no|poe no|fica no|fica em) )?(o )?modo (silencioso|silencio)", t)
                or re.fullmatch(r"(fica|fique) (quieto|calado|em silencio)|nao fala( nada)?|so escreve|"
                                r"responde (so )?(por escrito|na tela|na ilha)|sem voz", t)):
            self.alternar_silencio(True)
            return

        if re.search(r"\b(esquece|esqueca|apaga|apague) (os|todos os) atalhos( aprendidos)?\b", t):
            salvar_aprendidos({"vistos": {}, "atalhos": {}})
            self.voz.falar("Pronto, esqueci os atalhos que aprendi.")
            return
        if re.search(r"\b(esquece|esqueca|apaga|apague) (esse|este|o ultimo) atalho\b", t) and self.ultimo_atalho:
            d = carregar_aprendidos()
            d["atalhos"].pop(self.ultimo_atalho, None)
            salvar_aprendidos(d)
            self.voz.falar("Certo, esqueci esse atalho.")
            return
        if self._usar_atalho(t):
            log(f"Atalho aprendido em {time.time() - t0:.2f}s")
            return

        if self.claude.ocupado and origem == "interrupcao":
            fim = time.time() + 4  # o pedido anterior acabou de ser interrompido: espera ele encerrar
            while self.claude.ocupado and time.time() < fim:
                time.sleep(0.1)
        if self.claude.ocupado:
            self.voz.falar("Ainda estou no pedido anterior. Diga para, para cancelar.")
            self.aviso.mostrar("parada")
            return
        self.claude.pedir(texto)

    def rodar(self):
        dica = "Diga \"Merlin\" ou segure o Ctrl direito." if self.escuta else "Segure o Ctrl direito e fale."
        self.aviso.mostrar("resposta", f"Merlin pronto. {dica}", 4)
        self.voz.falar("Merlin pronto.")
        log(f"Pronto. Segure '{CFG['tecla_falar']}' para falar; Esc duas vezes para parar.")
        try:
            self._bandeja()
        except Exception as e:
            log(f"Ícone da bandeja indisponível: {e!r}")
        self.aviso.root.mainloop()

    def _bandeja(self):
        """Ícone perto do relógio: liga/desliga a escuta, troca o monitor e fecha o Merlin."""
        import pystray
        from PIL import Image

        def escuta_ligada(_):
            return bool(self.escuta and self.escuta.ligada)

        def alternar_escuta(icon, _):
            if self.escuta:
                self.escuta.ligada = not self.escuta.ligada
                self.aviso.mostrar("info", "Ativação por voz " + ("ligada" if self.escuta.ligada else "desligada"), 2)

        def monitor(n):
            def acao(icon, _):
                mudar_monitor(str(n))
                self.aviso.ir_para_monitor(monitor_atual())
                self.aviso.mostrar("rapido", f"Monitor {n}", 2)
            return acao

        def sair(icon, _):
            log("Fechado pelo ícone da bandeja")
            icon.stop()
            os._exit(0)

        imagem = Image.open(BASE / "merlin.png").convert("RGBA")
        cinza = imagem.convert("LA").convert("RGBA")
        cinza.putalpha(imagem.getchannel("A").point(lambda a: a * 0.55))
        self.img_icone, self.img_cinza = imagem, cinza

        def pausar(icon, _):
            self.alternar_pausa()

        def avisos(icon, _):
            ligar = not CFG.get("avisos_ligados", True)
            CFG["avisos_ligados"] = ligar
            salvar_config("avisos_ligados")
            self.aviso.mostrar("info", "Avisos " + ("ligados" if ligar else "desligados"), 2)

        def silencio(icon, _):
            self.alternar_silencio()

        def ilha_no_lugar(icon, _):
            self._ilha_movida((0, 0))
            self.aviso.desloc = (0, 0)
            self.aviso.ir_para_monitor(monitor_atual())

        def ditado(icon, _):
            if self.escuta and self.escuta.ditado:
                self.desligar_ditado()
            elif not self.pausado:
                threading.Thread(target=self.ligar_ditado, daemon=True).start()

        def microfone(nome):
            def acao(icon, _):
                CFG["microfone"] = nome
                salvar_config()
                try:
                    self.grav.abrir()
                    self.aviso.mostrar("rapido", f"Microfone: {self.grav.nome}", 3)
                except Exception as e:
                    log(f"Falha ao trocar o microfone: {e!r}")
                    self.aviso.mostrar("erro", "Não consegui abrir esse microfone", 4)
            return acao

        def iniciar(icon, _):
            iniciar_com_windows(not inicia_com_windows())

        mics = [pystray.MenuItem("Padrão do Windows", microfone(""), checked=lambda _: not CFG.get("microfone"),
                                 radio=True)]
        for nome in Gravador.microfones():
            mics.append(pystray.MenuItem(nome, microfone(nome), radio=True,
                                         checked=lambda _, n=nome: CFG.get("microfone") == n))

        itens = [pystray.MenuItem("Pausar o Merlin", pausar, checked=lambda _: self.pausado, default=True),
                 pystray.MenuItem("Modo silencioso (só na ilha)", silencio,
                                  checked=lambda _: bool(CFG.get("modo_silencioso"))),
                 pystray.Menu.SEPARATOR,
                 pystray.MenuItem("Ativação por voz (\"Merlin\")", alternar_escuta, checked=escuta_ligada),
                 pystray.MenuItem("Modo ditado", ditado, checked=lambda _: bool(self.escuta and self.escuta.ditado)),
                 pystray.MenuItem("Microfone", pystray.Menu(*mics))]
        for n in range(1, len(monitores()) + 1):
            itens.append(pystray.MenuItem(f"Trabalhar no monitor {n}", monitor(n),
                                          checked=lambda _, n=n: numero_monitor() == n, radio=True))
        itens += [pystray.Menu.SEPARATOR,
                  pystray.MenuItem("Avisos (downloads, jogo, microfone)", avisos,
                                   checked=lambda _: CFG.get("avisos_ligados", True)),
                  pystray.MenuItem("Editar o vocabulário", lambda *_: os.startfile(Transcritor.ARQ_VOCAB)),
                  pystray.MenuItem("Ilha de volta ao topo", ilha_no_lugar),
                  pystray.MenuItem("Iniciar com o Windows", iniciar, checked=lambda _: inicia_com_windows()),
                  pystray.MenuItem("Abrir a pasta do Merlin", lambda *_: os.startfile(BASE)),
                  pystray.MenuItem("Ver o histórico", lambda *_: os.startfile(BASE / "merlin.log")),
                  pystray.MenuItem("Fechar o Merlin", sair)]
        self.icone = pystray.Icon("Merlin", imagem, "Merlin (clique para pausar)", pystray.Menu(*itens))
        self.icone.run_detached()


if __name__ == "__main__":
    import win32api
    import win32event
    import winerror
    _trava = win32event.CreateMutex(None, False, "Merlin-assistente-de-voz")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        ctypes.windll.user32.MessageBoxW(0, "O Merlin já está aberto. Procure o ícone dele perto do relógio.",
                                         "Merlin", 0x40)
        sys.exit(0)
    Merlin().rodar()

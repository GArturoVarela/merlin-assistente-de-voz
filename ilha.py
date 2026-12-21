# -*- coding: utf-8 -*-
"""Ilha do Merlin: painel flutuante preto, com visual de HUD, no topo do monitor escolhido.

Desenhada com o Pillow (antialias por superamostragem) e mostrada numa janela Tk
transparente que não rouba o foco. O clique atravessa as partes transparentes; o painel
pode ser arrastado (dois cliques voltam ao lugar) e mostra botões quando o mouse passa por cima.
Estados: parada, ouvindo, entendendo, pensando, rapido, resposta, confirmar, erro, info.
"""
import ctypes
import math
import queue
import time
import tkinter as tk

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageTk

CHAVE = (1, 2, 3)  # cor que vira transparente
LARG, ALT = 680, 240
TOPO = 10
SS = 2  # superamostragem
FONTES = r"C:\Windows\Fonts"
user32 = ctypes.windll.user32

COR = {
    "parada": (90, 98, 110), "ouvindo": (34, 211, 238), "entendendo": (34, 211, 238),
    "pensando": (167, 139, 250), "rapido": (52, 211, 153), "resposta": (96, 165, 250),
    "confirmar": (251, 191, 36), "erro": (248, 113, 113), "info": (156, 163, 175),
    "ditado": (244, 114, 182),
}
CORPO = (4, 5, 7)
BRANCO, CINZA, CINZA_ESC, TEXTO_APAGADO = (236, 240, 245), (120, 128, 140), (48, 54, 64), (140, 146, 158)


def mistura(c, k):
    return tuple(int(v * k) for v in c)


def fonte(nome, tam):
    try:
        return ImageFont.truetype(f"{FONTES}\\{nome}", tam * SS)
    except OSError:
        return ImageFont.truetype(f"{FONTES}\\segoeui.ttf", tam * SS)


BOTOES_PARADA = ["falar", "repetir", "ditado", "silencio", "pausar", "monitor"]
DICAS_BOTAO = {"falar": "Falar", "repetir": "Repetir", "ditado": "Ditado", "pausar": "Pausar",
               "retomar": "Retomar", "monitor": "Outro monitor", "cancelar": "Cancelar",
               "silencio": "Modo silencioso", "falar_alto": "Voltar a falar"}
AMBAR = (251, 191, 36)


class Ilha:
    def __init__(self, nivel=lambda: 0.0, parada_visivel=True, monitor=(0, 0, 1920, 1080),
                 deslocamento=(0, 0), ao_botao=None, ao_mover=None):
        self.desloc = tuple(deslocamento or (0, 0))
        self.ao_botao = ao_botao or (lambda nome: None)
        self.ao_mover = ao_mover or (lambda d: None)
        self.monitor = monitor
        self.hover = False
        self.mouse = (-1, -1)
        self.botoes = []  # (x0, y0, x1, y1, nome) em coordenadas da janela
        self.arrasto = None
        self.pausado = False
        self.silencioso = False  # modo silencioso: traço âmbar na ilha parada
        self.tarefas = 0  # tarefas em segundo plano: arco violeta girando na ilha parada
        self.conversa = False  # conversa contínua aberta: ponto ciano pulsando na ilha parada
        self.root = r = tk.Tk()
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        hexa = "#%02x%02x%02x" % CHAVE
        r.configure(bg=hexa)
        r.attributes("-transparentcolor", hexa)
        self.cv = tk.Canvas(r, width=LARG, height=ALT, bg=hexa, highlightthickness=0)
        self.cv.pack()
        self.foto = ImageTk.PhotoImage(Image.new("RGB", (LARG, ALT), CHAVE))
        self.cv.create_image(0, 0, image=self.foto, anchor="nw")
        self.mover(monitor)
        r.update_idletasks()
        hwnd = user32.GetParent(r.winfo_id())
        ex = user32.GetWindowLongW(hwnd, -20)
        # NOACTIVATE (não rouba o foco) | TOOLWINDOW | LAYERED. As áreas transparentes deixam o clique passar;
        # o painel em si recebe o mouse (arrastar e botões).
        user32.SetWindowLongW(hwnd, -20, (ex | 0x08000000 | 0x80 | 0x80000) & ~0x20)
        self.cv.bind("<Enter>", lambda e: self._sobre(True, e))
        self.cv.bind("<Leave>", lambda e: self._sobre(False, e))
        self.cv.bind("<Motion>", lambda e: setattr(self, "mouse", (e.x, e.y)))
        self.cv.bind("<ButtonPress-1>", self._apertou)
        self.cv.bind("<B1-Motion>", self._arrastou)
        self.cv.bind("<ButtonRelease-1>", self._soltou)
        self.cv.bind("<Double-Button-1>", self._duplo)

        self.f_txt = fonte("SegUIVar.ttf", 12)
        self.f_tit = fonte("bahnschrift.ttf", 13)
        self.f_rot = fonte("bahnschrift.ttf", 9)
        self.f_mono = fonte("consola.ttf", 10)
        try:
            self.f_dica = ImageFont.truetype(f"{FONTES}\\SegUIVar.ttf", 11)
        except OSError:
            self.f_dica = ImageFont.truetype(f"{FONTES}\\segoeui.ttf", 11)
        self.dica = None
        self.origem = (0, 0)
        self.nivel = nivel
        self.niveis = [0.0] * 28
        self.parada_visivel = parada_visivel
        self.q = queue.Queue()
        self.base = None
        self.estado, self.texto, self.t_estado, self.fim = "parada", "", time.time(), None
        self.linhas = []
        self.w, self.h = self._alvo()
        self.tw, self.th = self.w, self.h
        self.cor = COR["parada"]
        r.after(16, self._quadro)

    # ---------------------------------------------------------- API (thread-safe)
    def mostrar(self, estado, texto="", segundos=None):
        self.q.put((estado, texto, segundos))

    def fixar_base(self, estado=None, texto="", t0=None):
        """Estado ao qual a ilha volta quando um aviso temporário acaba."""
        self.q.put(("__base__", (estado, texto, t0), None))

    def ir_para_monitor(self, monitor):
        self.q.put(("__monitor__", monitor, None))

    def legenda(self, texto):
        """Atualiza o texto ao vivo (o que a pessoa está falando) sem reiniciar o estado."""
        self.q.put(("__legenda__", texto, None))

    # ------------------------------------------------------------------ mouse
    def _sobre(self, dentro, e):
        self.hover = dentro
        self.mouse = (e.x, e.y) if dentro else (-1, -1)
        self.tw, self.th = self._alvo()

    def _apertou(self, e):
        self.arrasto = (e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y(), False)

    def _arrastou(self, e):
        if not self.arrasto:
            return
        x0, y0, wx, wy, _ = self.arrasto
        dx, dy = e.x_root - x0, e.y_root - y0
        if abs(dx) + abs(dy) > 4:
            self.arrasto = (x0, y0, wx, wy, True)
            self.root.geometry(f"+{wx + dx}+{wy + dy}")

    def _soltou(self, e):
        if not self.arrasto:
            return
        arrastou = self.arrasto[4]
        self.arrasto = None
        if arrastou:
            l, t, w, h = self.monitor
            self.desloc = (self.root.winfo_x() - (l + (w - LARG) // 2), self.root.winfo_y() - t)
            self.ao_mover(self.desloc)
            return
        for x0, y0, x1, y1, nome in self.botoes:
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                self.ao_botao(nome)
                return

    def _duplo(self, e):
        """Dois cliques: volta a ilha para o lugar padrão (topo, no centro)."""
        self.desloc = (0, 0)
        self.ao_mover(self.desloc)
        self.mover(self.monitor)

    # ------------------------------------------------------------------ interno
    def mover(self, monitor):
        self.monitor = monitor
        l, t, w, h = monitor
        dx, dy = self.desloc
        x = l + (w - LARG) // 2 + dx
        y = t + dy
        self.root.geometry(f"{LARG}x{ALT}+{x}+{y}")  # "+-1000" = 1000 px à esquerda do principal

    def _medir(self, texto, f):
        return f.getlength(texto) / SS

    def _cortar(self, texto, f, maxw):
        if self._medir(texto, f) <= maxw:
            return texto
        while texto and self._medir(texto + "…", f) > maxw:
            texto = texto[:-1]
        return texto.rstrip() + "…"

    def _quebrar(self, texto, f, maxw, max_linhas=6):
        linhas, atual = [], ""
        for p in texto.split():
            teste = f"{atual} {p}".strip()
            if self._medir(teste, f) <= maxw or not atual:
                atual = teste
            else:
                linhas.append(atual)
                atual = p
        if atual:
            linhas.append(atual)
        if len(linhas) > max_linhas:
            linhas = linhas[:max_linhas]
            linhas[-1] = self._cortar(linhas[-1] + " …", f, maxw)
        return linhas

    def _alvo(self):
        e, t = self.estado, self.texto
        if e == "parada":
            if self.hover:
                return 26 + 44 * len(BOTOES_PARADA), 50
            return (128, 32) if self.parada_visivel else (0, 0)
        if e == "ouvindo":
            if t:
                return max(330, min(640, self._medir(t, self.f_txt) + 190)), 50
            return 330, 50
        if e == "entendendo":
            return 270, 50
        if e == "pensando":
            return max(340, min(640, self._medir(t, self.f_txt) + 150)), 50
        if e == "ditado":
            return max(380, min(640, self._medir(t, self.f_txt) + 230)), 50
        if e in ("rapido", "info", "erro"):
            return max(250, min(640, self._medir(t, self.f_txt) + 140)), 50
        larg = max(340, min(640, self._medir(t, self.f_txt) + 100))
        self.linhas = self._quebrar(t, self.f_txt, larg - 90)
        alt = 44 + 21 * len(self.linhas) + (18 if e == "confirmar" else 0)
        return larg, min(ALT - TOPO - 8, max(60, alt))

    def _trocar(self, estado, texto, segundos):
        if estado == "parada" and self.base:
            estado, texto, _ = self.base
        self.estado, self.texto, self.t_estado = estado, texto, time.time()
        self.fim = time.time() + segundos if segundos else None
        self.tw, self.th = self._alvo()

    def _quadro(self):
        try:
            while True:
                estado, texto, seg = self.q.get_nowait()
                if estado == "__base__":
                    self.base = texto if texto[0] else None
                    if not self.base and self.estado in ("pensando", "ditado"):
                        self._trocar("parada", "", None)
                    continue
                if estado == "__monitor__":
                    self.mover(texto)
                    continue
                if estado == "__legenda__":
                    if self.estado in ("ouvindo", "ditado"):
                        self.texto = texto
                        self.tw, self.th = self._alvo()
                    continue
                self._trocar(estado, texto, seg)
        except queue.Empty:
            pass
        agora = time.time()
        if self.fim and agora > self.fim:
            self._trocar("parada", "", None)
        self.niveis = self.niveis[1:] + [min(1.0, self.nivel() * 16)]
        self.w += (self.tw - self.w) * 0.22
        self.h += (self.th - self.h) * 0.22
        alvo = COR.get(self.estado, COR["info"])
        self.cor = tuple(int(c + (a - c) * 0.2) for c, a in zip(self.cor, alvo))
        try:
            self._desenhar(agora)
        except Exception:
            pass
        parado = self.estado == "parada" and abs(self.w - self.tw) < 0.5 and not self.hover and not self.tarefas and not self.conversa
        self.root.after(66 if parado else 33, self._quadro)

    # ---------------------------------------------------------------- desenho
    def _desenhar(self, agora):
        quadro = Image.new("RGB", (LARG, ALT), CHAVE)
        w, h = self.w, self.h
        if w >= 12:
            m = 6
            rw, rh = int(w + 2 * m), int(h + 2 * m)
            img = Image.new("RGB", (rw * SS, rh * SS), CHAVE)
            self.origem = (int((LARG - rw) / 2), TOPO - m)  # onde o painel fica na janela
            self.botoes_novos = []
            self.dica = None
            self._painel(img, m, w, h, agora)
            self.botoes = self.botoes_novos
            img = img.resize((rw, rh), Image.LANCZOS)
            quadro.paste(img, self.origem)
            if self.dica:  # nome do botão sob o mouse, logo abaixo da ilha
                texto, jx, jy = self.dica
                dq = ImageDraw.Draw(quadro)
                f = self.f_dica
                lw = f.getlength(texto)
                bx0, by0 = int(jx - lw / 2 - 7), int(self.origem[1] + rh + 4)
                dq.rounded_rectangle((bx0, by0, bx0 + lw + 14, by0 + 20), 6, fill=CORPO, outline=CINZA_ESC)
                dq.text((jx, by0 + 10), texto, font=f, fill=BRANCO, anchor="mm")
        else:
            self.botoes = []
        self.foto.paste(quadro)

    def _painel(self, img, m, w, h, agora):
        d = ImageDraw.Draw(img)
        s = SS
        x0, y0, x1, y1 = m * s, m * s, (m + w) * s, (m + h) * s
        r = min(h / 2, 25) * s
        cor = self.cor
        ativo = self.estado != "parada"
        if ativo:  # brilho externo discreto
            d.rounded_rectangle((x0 - 4 * s, y0 - 4 * s, x1 + 4 * s, y1 + 4 * s), r + 4 * s,
                                fill=mistura(cor, 0.07))
            d.rounded_rectangle((x0 - 2 * s, y0 - 2 * s, x1 + 2 * s, y1 + 2 * s), r + 2 * s,
                                fill=mistura(cor, 0.18))
        d.rounded_rectangle((x0, y0, x1, y1), r, fill=CORPO,
                            outline=mistura(cor, 0.6 if ativo else 0.32), width=s)
        d.line((x0 + r, y0 + 2 * s, x1 - r, y0 + 2 * s), fill=(24, 28, 34), width=s)  # reflexo
        if abs(w - self.tw) > 14 or abs(h - self.th) > 8:
            return
        e, t, dt = self.estado, self.texto, agora - self.t_estado
        cy = (y0 + 25 * s) if h > 56 else (y0 + y1) / 2

        if e == "parada":
            if self.hover and h > 40:
                troca = {"pausar": "retomar" if self.pausado else "pausar",
                         "silencio": "falar_alto" if self.silencioso else "silencio"}
                nomes = [troca.get(n, n) for n in BOTOES_PARADA]
                for i, nome in enumerate(nomes):
                    self._botao(d, x0 + (13 + 22 + 44 * i) * s, cy, nome)
                return
            k = 0.35 + 0.4 * (0.5 + 0.5 * math.sin(agora * 2.2))
            cx = (x0 + x1) / 2
            corp = (150, 150, 150) if self.pausado else (AMBAR if self.silencioso else COR["ouvindo"])
            d.rounded_rectangle((cx - 11 * s, cy - 1.5 * s, cx + 11 * s, cy + 1.5 * s), 2 * s,
                                fill=mistura(corp, k))
            if self.conversa:  # conversa aberta: ponto pulsando à esquerda
                px, p = x0 + 22 * s, (2.5 + 1.5 * (0.5 + 0.5 * math.sin(agora * 3))) * s
                d.ellipse((px - p, cy - p, px + p, cy + p), fill=COR["ouvindo"])
            if self.tarefas:  # tarefa em segundo plano: arco girando à direita
                ax, R = x1 - 22 * s, 6 * s
                a0 = (agora * 300) % 360
                d.arc((ax - R, cy - R, ax + R, cy + R), a0, a0 + 250, fill=COR["pensando"], width=int(1.6 * s))
            return

        self._nucleo(d, x0 + 27 * s, cy, e, dt, agora)
        tx = x0 + 50 * s
        if e == "ouvindo":
            d.text((tx, cy), "OUVINDO", font=self.f_tit, fill=BRANCO, anchor="lm")
            n = len(self.niveis) if not t else 10
            bx = x1 - 24 * s - n * 5 * s
            for i, v in enumerate(self.niveis[-n:]):
                a = (1.5 + v * 15) * s
                d.rounded_rectangle((bx + i * 5 * s, cy - a, bx + i * 5 * s + 2 * s, cy + a), s,
                                    fill=mistura(cor, 0.4 + 0.6 * v))
            if t:  # legenda ao vivo: o que a pessoa está dizendo
                tx2 = tx + self.f_tit.getlength("OUVINDO") + 14 * s
                d.line((tx2 - 7 * s, cy - 8 * s, tx2 - 7 * s, cy + 8 * s), fill=CINZA_ESC, width=s)
                larg = (bx - tx2) / s - 12
                txt = t if self._medir(t, self.f_txt) <= larg else "…" + t[-200:]
                while txt != t and len(txt) > 2 and self._medir(txt, self.f_txt) > larg:
                    txt = "…" + txt[2:]  # mostra o fim da frase, que é o que acabou de ser dito
                d.text((tx2, cy), txt, font=self.f_txt, fill=BRANCO, anchor="lm")
        elif e == "entendendo":
            pontos = "." * (1 + int(dt * 3) % 3)
            d.text((tx, cy), "PROCESSANDO" + pontos, font=self.f_tit, fill=BRANCO, anchor="lm")
            self._rotulo(d, x1, cy)
        elif e == "pensando":
            t0 = self.base[2] if self.base and self.base[2] else self.t_estado
            seg = int(agora - t0)
            d.text((x1 - 22 * s, cy), f"{seg // 60:02d}:{seg % 60:02d}", font=self.f_mono,
                   fill=CINZA, anchor="rm")
            txt = self._cortar(t, self.f_txt, w - 50 - 76)
            d.text((tx, cy), txt, font=self.f_txt, fill=TEXTO_APAGADO, anchor="lm")
            self._varredura(img, tx, cy, txt, dt)
        elif e == "ditado":
            d.text((tx, cy), "DITADO", font=self.f_tit, fill=mistura(cor, 1.0), anchor="lm")
            t0 = self.base[2] if self.base and self.base[2] else self.t_estado
            seg = int(agora - t0)
            d.text((x1 - 22 * s, cy), f"{seg // 60:02d}:{seg % 60:02d}", font=self.f_mono,
                   fill=CINZA, anchor="rm")
            tx2 = tx + self.f_tit.getlength("DITADO") + 14 * s
            d.line((tx2 - 7 * s, cy - 8 * s, tx2 - 7 * s, cy + 8 * s), fill=CINZA_ESC, width=s)
            d.text((tx2, cy), self._cortar(t, self.f_txt, (x1 - tx2) / s - 70), font=self.f_txt,
                   fill=BRANCO if dt < 1.5 else TEXTO_APAGADO, anchor="lm")
        elif e in ("rapido", "info", "erro"):
            d.text((tx, cy), self._cortar(t, self.f_txt, w - 50 - 84), font=self.f_txt,
                   fill=BRANCO, anchor="lm")
            self._rotulo(d, x1, cy)
        elif e in ("resposta", "confirmar"):
            titulo = "MERLIN" if e == "resposta" else "CONFIRMAR"
            d.text((tx, y0 + 16 * s), titulo, font=self.f_rot, fill=mistura(cor, 0.95), anchor="lm")
            fim_tit = tx + self.f_rot.getlength(titulo) + 10 * s
            d.line((fim_tit, y0 + 16 * s, x1 - 24 * s, y0 + 16 * s), fill=CINZA_ESC, width=s)
            y = y0 + 30 * s
            for linha in self.linhas:
                d.text((tx, y), linha, font=self.f_txt, fill=BRANCO, anchor="lt")
                y += 21 * s
            if e == "confirmar":
                d.text((tx, y1 - 14 * s), "Diga \"sim\" ou \"não\"", font=self.f_rot, fill=CINZA,
                       anchor="lm")
        if self.hover:  # mouse em cima: botão de cancelar no canto direito, por cima do que houver ali
            bx = x1 - 22 * s
            extra = e in ("resposta", "info", "rapido", "erro")
            d.rectangle((bx - (52 if extra else 44) * s, cy - 14 * s, x1 - 10 * s, cy + 14 * s), fill=CORPO)
            if extra:
                self._botao(d, bx - 32 * s, cy, "repetir")
            self._botao(d, bx, cy, "cancelar")

    # ---------------------------------------------------------------- botões
    def _botao(self, d, cx, cy, nome):
        """Desenha um botão redondo com ícone e registra a área clicável (em coordenadas da janela)."""
        s = SS
        ox, oy = self.origem
        jx, jy = ox + cx / s, oy + cy / s
        self.botoes_novos.append((jx - 16, jy - 16, jx + 16, jy + 16, nome))
        mx, my = self.mouse
        sobre = abs(mx - jx) <= 16 and abs(my - jy) <= 16
        R = 14 * s
        cor = (239, 68, 68) if nome == "cancelar" else COR["ouvindo"]
        d.ellipse((cx - R, cy - R, cx + R, cy + R), fill=mistura(cor, 0.28 if sobre else 0.1),
                  outline=mistura(cor, 0.8 if sobre else 0.35), width=s)
        c = BRANCO if sobre else (200, 205, 212)
        w = int(1.6 * s)
        if nome == "falar":  # microfone
            d.rounded_rectangle((cx - 3 * s, cy - 7 * s, cx + 3 * s, cy + 2 * s), 3 * s, fill=c)
            d.arc((cx - 5.5 * s, cy - 4 * s, cx + 5.5 * s, cy + 4.5 * s), 0, 180, fill=c, width=w)
            d.line((cx, cy + 4.5 * s, cx, cy + 7 * s), fill=c, width=w)
        elif nome == "repetir":  # seta circular
            d.arc((cx - 6 * s, cy - 6 * s, cx + 6 * s, cy + 6 * s), 40, 330, fill=c, width=w)
            d.polygon([(cx + 6.5 * s, cy - 6 * s), (cx + 6.5 * s, cy - 0.5 * s), (cx + 1.5 * s, cy - 3 * s)], fill=c)
        elif nome == "ditado":  # linhas de texto
            for i, l in enumerate((10, 10, 6)):
                y = cy - 4.5 * s + i * 4.5 * s
                d.line((cx - 5 * s, y, cx - 5 * s + l * s, y), fill=c, width=w)
        elif nome == "pausar":
            d.rectangle((cx - 4.5 * s, cy - 5.5 * s, cx - 1.5 * s, cy + 5.5 * s), fill=c)
            d.rectangle((cx + 1.5 * s, cy - 5.5 * s, cx + 4.5 * s, cy + 5.5 * s), fill=c)
        elif nome == "retomar":
            d.polygon([(cx - 3.5 * s, cy - 6 * s), (cx - 3.5 * s, cy + 6 * s), (cx + 6 * s, cy)], fill=c)
        elif nome == "monitor":
            d.rounded_rectangle((cx - 7 * s, cy - 5.5 * s, cx + 7 * s, cy + 3.5 * s), s, outline=c, width=w)
            d.line((cx - 3.5 * s, cy + 6.5 * s, cx + 3.5 * s, cy + 6.5 * s), fill=c, width=w)
        elif nome in ("silencio", "falar_alto"):  # alto-falante; riscado quando já está em silêncio
            d.polygon([(cx - 7 * s, cy - 2.5 * s), (cx - 4 * s, cy - 2.5 * s), (cx + 0.5 * s, cy - 6.5 * s),
                       (cx + 0.5 * s, cy + 6.5 * s), (cx - 4 * s, cy + 2.5 * s), (cx - 7 * s, cy + 2.5 * s)], fill=c)
            if nome == "silencio":
                d.line((cx + 3 * s, cy - 3 * s, cx + 7 * s, cy + 3 * s), fill=c, width=w)
                d.line((cx + 3 * s, cy + 3 * s, cx + 7 * s, cy - 3 * s), fill=c, width=w)
            else:
                d.arc((cx - 2 * s, cy - 5 * s, cx + 7 * s, cy + 5 * s), -50, 50, fill=c, width=w)
        elif nome == "cancelar":
            d.line((cx - 4.5 * s, cy - 4.5 * s, cx + 4.5 * s, cy + 4.5 * s), fill=c, width=2 * s)
            d.line((cx - 4.5 * s, cy + 4.5 * s, cx + 4.5 * s, cy - 4.5 * s), fill=c, width=2 * s)
        if sobre:  # dica do botão, embaixo
            dica = DICAS_BOTAO.get(nome, nome)
            self.dica = (dica, jx, jy + 24)

    def _varredura(self, img, tx, cy, txt, dt):
        """Faixa de brilho que corre pelo texto enquanto o Merlin pensa."""
        s = SS
        larg = self.f_txt.getlength(txt)
        pos = tx + (dt * 220 * s) % (larg + 160 * s) - 80 * s
        mascara = Image.new("L", img.size, 0)
        ImageDraw.Draw(mascara).text((tx, cy), txt, font=self.f_txt, fill=255, anchor="lm")
        faixa = Image.new("L", img.size, 0)
        fd = ImageDraw.Draw(faixa)
        for i in range(-20, 20):
            fd.rectangle((pos + i * 3 * s, 0, pos + (i + 1) * 3 * s, img.height),
                         fill=int(255 * (1 - abs(i) / 20)))
        img.paste(BRANCO, mask=ImageChops.multiply(mascara, faixa))

    def _rotulo(self, d, x1, cy):
        d.text((x1 - 22 * SS, cy), "MERLIN", font=self.f_rot, fill=CINZA, anchor="rm")

    def _nucleo(self, d, cx, cy, e, dt, agora):
        """Ícone de núcleo: anel fino, três arcos girando e um ponto central."""
        s, cor = SS, self.cor
        R = 11 * s
        d.ellipse((cx - R, cy - R, cx + R, cy + R), outline=mistura(cor, 0.3), width=s)
        simbolo = {"rapido": "ok", "erro": "!", "confirmar": "?", "info": "i"}.get(e)
        if simbolo:
            d.ellipse((cx - 7 * s, cy - 7 * s, cx + 7 * s, cy + 7 * s), fill=cor)
            if simbolo == "ok":  # visto desenhado à mão (a fonte não tem o caractere)
                d.line((cx - 3.5 * s, cy, cx - s, cy + 2.5 * s, cx + 3.5 * s, cy - 2.5 * s),
                       fill=CORPO, width=int(1.6 * s), joint="curve")
            else:
                d.text((cx, cy + s), simbolo, font=self.f_rot, fill=CORPO, anchor="mm")
            return
        vel = {"pensando": 320, "entendendo": 260, "ouvindo": 90, "ditado": 60}.get(e, 40)
        ang = (agora * vel) % 360
        for k in range(3):
            a0 = ang + k * 120
            d.arc((cx - R, cy - R, cx + R, cy + R), a0, a0 + 55, fill=cor, width=2 * s)
        if e in ("ouvindo", "ditado"):
            p = (2.5 + 4.5 * max(self.niveis[-4:])) * s
        elif e in ("pensando", "entendendo"):
            p = (3 + 1.2 * math.sin(dt * 6)) * s
        else:
            p = 3.5 * s
        d.ellipse((cx - p, cy - p, cx + p, cy + p), fill=cor)

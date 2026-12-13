"""
LiveGrab — baixa VOD de live do YouTube

Antes chamava youtube_downloader.py e a janela era Tkinter puro. O que
muda aqui e so a camada de tela: CustomTkinter no tema escuro/verde,
cartao de preview com miniatura, icone proprio. O miolo do download
continua o mesmo, e cada decisao dele veio de um problema real:

1. PROGRESSO CORRETO EM VOD DE LIVE
   Em video fragmentado — que e o caso de toda VOD de live — o tamanho
   total nao vem preenchido. Dividir por ele fazia a barra pular para
   100% no primeiro pedaco. Agora usa a contagem de fragmentos; se nem
   isso houver, mostra o tamanho ja baixado em vez de inventar
   porcentagem.

2. NAO RECODIFICA
   Em 4K o YouTube so entrega VP9/AV1. Mandar tudo para um conversor de
   MP4 recodificava a live inteira: horas de maquina e mais uma geracao
   de perda. O padrao e MKV, que aceita VP9/AV1 por remux — segundos,
   sem perda. MP4 continua disponivel e pede H.264, que tambem remuxa
   direto (mas o YouTube so tem H.264 ate 1080p).

3. FRAGMENTOS EM PARALELO E TOLERANCIA A QUEDA
   Uma live de 3 h em 4K passa de 30 GB. Sem baixar fragmentos em
   paralelo e lento demais, e sem novas tentativas qualquer oscilacao da
   conexao joga fora o que ja foi baixado.

4. LEGENDA AUTOMATICA DO YOUTUBE
   O YouTube ja transcreve a live sozinho, e com tempo por palavra — que
   e exatamente o que a legenda estilo Shorts precisa. Dispensa rodar
   Whisper depois, a etapa mais pesada do pipeline.

   A legenda e baixada numa passada separada, DEPOIS do video, e escolhe
   um unico idioma. Pedir "pt.*" casava pt, pt-orig e pt-PT: baixava o
   mesmo arquivo varias vezes e na terceira o YouTube respondia HTTP 429.
   Pior, como estava no mesmo passo do video, a falha derrubava o
   download inteiro.

5. TEXTO LIMPO AO LADO DA LEGENDA
   A legenda automatica rola na tela, entao o .vtt repete cada frase uma
   porcao de vezes e vem cheio de marcacao. Junto dele sai um .txt com
   uma linha por fala e o tempo na frente, pronto para o pipeline usar.

6. DOWNLOAD DE TRECHO
   Baixa so o pedaco pedido em vez da live inteira. E o que torna o
   pipeline viavel: analisa numa copia leve em 720p, e depois busca
   apenas os momentos escolhidos em 4K. Troca ~40 GB por ~3 GB.
"""

import html
import io
import os
import queue
import re
import sys
import threading
import time
import urllib.request
from tkinter import filedialog, messagebox

APP_NAME = "LiveGrab"


def _faltando(pacote):
    """Sem a dependencia nao ha janela para mostrar o erro.

    O app roda com --windowed, entao nao existe console: o print se
    perde e o usuario ve o programa abrir e fechar. O messagebox e o
    unico canal que sobra — e ele so precisa do tkinter, que vem com o
    proprio Python.
    """
    from tkinter import Tk
    raiz = Tk()
    raiz.withdraw()
    messagebox.showerror(
        APP_NAME, f"{pacote} não encontrado.\n\n"
                  "Execute 'instalar_e_rodar.bat' para instalar o que falta.")
    sys.exit(1)


try:
    import customtkinter as ctk
except ImportError:
    _faltando("customtkinter")

try:
    from PIL import Image, ImageOps
except ImportError:
    _faltando("pillow")

try:
    import yt_dlp
except ImportError:
    _faltando("yt-dlp")

# download_ranges so existe em versoes recentes do yt-dlp
try:
    from yt_dlp.utils import download_range_func
except ImportError:
    download_range_func = None


# Os dois modos. Ficam em constante porque o texto do botao tambem e o
# valor comparado no resto do codigo — trocar a palavra na tela sem
# trocar aqui quebraria a escolha de formato sem dar erro.
MODE_VIDEO = "Vídeo"
MODE_AUDIO = "Só o áudio"

# ── Cores fora da paleta do tema ────────────────────────────────────────────
MUTED   = "#8A9299"
WARN    = "#E8B04B"
SUCCESS = "#2CC985"
ERROR   = "#FF6B6B"
CARD    = "#2B2B2B"
THUMB_BG = "#3A3D42"

VIDEO_FORMATS = ["MKV", "MP4", "WebM"]
AUDIO_FORMATS = ["MP3", "AAC", "WAV", "OGG"]

VIDEO_QUALITIES = ["Melhor qualidade", "2160p (4K)", "1440p", "1080p", "720p", "480p"]
AUDIO_QUALITIES = ["Melhor qualidade", "320 kbps", "192 kbps", "128 kbps"]

RES_MAP = {"2160p (4K)": "2160", "1440p": "1440", "1080p": "1080",
           "720p": "720", "480p": "480"}

# Acima disso o YouTube nao oferece H.264, entao MP4 exigiria recodificar
MP4_MAX_HEIGHT = 1080

# Quantos pedacos baixar ao mesmo tempo. 8 e conservador e ja acelera muito;
# subir demais nao ajuda e pode fazer o YouTube limitar a velocidade.
CONCURRENT_FRAGMENTS = 8

# Ordem de preferencia da legenda. Baixa UMA so: pedir todas as variantes
# de portugues trazia o mesmo arquivo repetido e terminava em HTTP 429.
# pt-orig e a transcricao no idioma original, sem passar por traducao.
SUB_PREFERENCE = ["pt-orig", "pt", "pt-BR", "pt-PT"]

# Espera depois da ultima tecla antes de ir buscar o video. Sem isso o
# preview dispara a cada caractere colado/digitado.
PREVIEW_DEBOUNCE_MS = 600
THUMB_SIZE = (176, 99)


# ── Helpers ─────────────────────────────────────────────────────────────────

def resource_path(rel):
    """Caminho de um arquivo que acompanha o programa.

    Dentro do .exe o PyInstaller extrai tudo num diretorio temporario e
    guarda o caminho em sys._MEIPASS — sem isso o icone funciona ao rodar
    o .py e some so na versao compilada.
    """
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def parse_time(text):
    """'1:23:45', '23:45' ou '45' -> segundos. Vazio -> None."""
    text = (text or "").strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError(f"Tempo invalido: {text}")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"Tempo invalido: {text}")
    seconds = 0.0
    for n in nums:
        seconds = seconds * 60 + n
    return seconds


def human_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_time(seconds):
    seconds = int(seconds or 0)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def safe_filename(name):
    """Tira do titulo o que o Windows nao aceita em nome de arquivo."""
    name = re.sub(r'[<>:"/\\|?*]', "", name or "")
    return re.sub(r"\s+", " ", name).strip()[:120]


# ── Limpeza da legenda ──────────────────────────────────────────────────────

CUE_RE = re.compile(r"^(\d\d:\d\d:\d\d\.\d\d\d)\s+-->")
TAG_RE = re.compile(r"<[^>]*>")


def clean_caption_line(line):
    """Tira a marcacao de uma linha do VTT e devolve o texto puro."""
    line = TAG_RE.sub("", line)          # <00:00:05.560> e <c>...</c>
    line = html.unescape(line)           # &gt;&gt;, &nbsp;
    line = line.replace("\xa0", " ")
    return re.sub(r"\s+", " ", line).strip()


def vtt_to_text(vtt_path, txt_path, keep_recent=6):
    """Converte o VTT do YouTube num texto com uma linha por fala.

    A legenda automatica rola na tela: cada frase reaparece nos blocos
    seguintes, entao o arquivo bruto repete tudo varias vezes. Aqui fica
    so a primeira aparicao de cada linha, com o tempo do bloco em que
    apareceu. `keep_recent` e a janela de comparacao — pequena de
    proposito, para nao engolir uma repeticao legitima la na frente.

    Devolve quantas linhas foram escritas.
    """
    with open(vtt_path, encoding="utf-8") as f:
        raw = f.read().splitlines()

    recent = []
    out = []
    stamp = None

    for line in raw:
        m = CUE_RE.match(line.strip())
        if m:
            stamp = m.group(1)[:8]       # hh:mm:ss, sem os milissegundos
            continue
        if not stamp:                    # cabecalho WEBVTT, Kind, Language
            continue
        text = clean_caption_line(line)
        if not text:
            continue
        if text in recent:
            continue
        recent.append(text)
        if len(recent) > keep_recent:
            recent.pop(0)
        out.append(f"[{stamp}] {text}")

    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + ("\n" if out else ""))
    return len(out)


class LiveGrab(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("560x860")
        self.minsize(460, 520)

        try:
            self.iconbitmap(resource_path(os.path.join("assets", "icon.ico")))
        except Exception:
            pass                         # sem icone o app ainda abre

        self._mode       = ctk.StringVar(value=MODE_VIDEO)
        self._fmt        = ctk.StringVar(value="MKV")
        self._quality    = ctk.StringVar(value="Melhor qualidade")
        self._url        = ctk.StringVar()
        self._dest       = ctk.StringVar(
            value=os.path.expanduser("~/Downloads").replace("/", "\\"))
        self._filename   = ctk.StringVar(value="")
        self._want_subs  = ctk.BooleanVar(value=True)
        self._want_clip  = ctk.BooleanVar(value=False)
        self._clip_start = ctk.StringVar(value="")
        self._clip_end   = ctk.StringVar(value="")

        # Relogio de sinal de vida. No modo trecho o yt-dlp entrega o
        # download ao ffmpeg e para de chamar o progress_hook: a janela
        # ficava congelada em "Iniciando download..." por minutos,
        # parecendo travada enquanto baixava normalmente.
        self._running   = False
        self._t0        = 0.0
        self._last_hook = 0.0
        self._phase     = "Iniciando"

        # Preview: o after_id cancela a busca agendada quando o usuario
        # continua digitando; o seq descarta a resposta de uma URL que ja
        # nao esta mais no campo.
        self._preview_after = None
        self._preview_seq   = 0
        self._thumb_ref     = None       # CTkImage precisa de referencia viva

        # Rotulos de texto corrido. O CTkLabel nao quebra linha sozinho:
        # sem um wraplength em pixel a frase sai reta e some na borda.
        self._wrap = []

        # Nenhuma thread toca a janela direto. O Tk so aceita chamada da
        # thread que criou a janela: usar after() de dentro de uma thread
        # estoura com "main thread is not in main loop". As threads
        # empilham funcoes aqui e o _pump executa cada uma no lugar certo.
        self._ui_q = queue.Queue()

        self._build_ui()
        self._url.trace_add("write", lambda *_: self._schedule_preview())
        self._pump()

    def _post_ui(self, fn):
        """Manda uma funcao para ser executada na thread da janela."""
        self._ui_q.put(fn)

    def _pump(self):
        while True:
            try:
                fn = self._ui_q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass                     # uma atualizacao de tela nao derruba o app
        self.after(50, self._pump)

    # ── UI ──────────────────────────────────────────────────────────────────

    def _build_ui(self):
        self._f_title = ctk.CTkFont(size=20, weight="bold")
        self._f_label = ctk.CTkFont(size=12)
        self._f_hint  = ctk.CTkFont(size=11)
        self._f_btn   = ctk.CTkFont(size=15, weight="bold")

        # O rodape entra ANTES do miolo, de proposito: empacotado
        # primeiro, ele reserva seu espaco e o botao Baixar nunca e o
        # primeiro a sumir quando a janela encolhe.
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=20, pady=(4, 16))
        self._dl_btn = ctk.CTkButton(footer, text="Baixar", height=48,
                                     font=self._f_btn, corner_radius=10,
                                     command=self._start_download)
        self._dl_btn.pack(fill="x")

        self._status = ctk.CTkLabel(footer, text="Pronto para baixar.",
                                    font=self._f_hint, text_color=MUTED,
                                    anchor="w")
        self._status.pack(fill="x", pady=(8, 0))
        self._bar = ctk.CTkProgressBar(footer, height=6)
        self._bar.set(0)
        self._bar.pack(fill="x", pady=(6, 0))

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(18, 10))
        ctk.CTkLabel(head, text=APP_NAME, font=self._f_title).pack(anchor="w")
        ctk.CTkLabel(head, text="VOD de live · 4K sem recodificar · trecho avulso",
                     font=self._f_hint, text_color=MUTED).pack(anchor="w")

        card = ctk.CTkScrollableFrame(self, fg_color="transparent")
        card.pack(fill="both", expand=True, padx=14)
        card.bind("<Configure>", self._refresh_wrap)

        # ── Link ──
        self._section(card, "Link do vídeo")
        self._url_row = ctk.CTkFrame(card, fg_color="transparent")
        self._url_row.pack(fill="x")
        ctk.CTkEntry(self._url_row, textvariable=self._url, height=38,
                     placeholder_text="https://www.youtube.com/watch?v=..."
                     ).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(self._url_row, text="Colar", width=72, height=38,
                      command=self._paste_url).pack(side="left", padx=(8, 0))

        self._build_preview(card)

        # ── Vídeo / áudio ──
        self._section(card, "O que baixar")
        ctk.CTkSegmentedButton(card, values=[MODE_VIDEO, MODE_AUDIO],
                               variable=self._mode, height=36,
                               command=lambda _: self._refresh_dropdowns()
                               ).pack(fill="x")

        # ── Container + qualidade ──
        dd = ctk.CTkFrame(card, fg_color="transparent")
        dd.pack(fill="x", pady=(14, 0))
        dd.columnconfigure((0, 1), weight=1, uniform="dd")
        self._warn_anchor = dd           # o aviso do MP4 entra logo abaixo

        left = ctk.CTkFrame(dd, fg_color="transparent")
        left.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(left, text="Formato do arquivo", font=self._f_label,
                     text_color=MUTED, anchor="w").pack(fill="x", pady=(0, 4))
        self._fmt_menu = ctk.CTkOptionMenu(left, values=VIDEO_FORMATS,
                                           variable=self._fmt, height=36,
                                           command=lambda _: self._on_choice_change())
        self._fmt_menu.pack(fill="x")

        right = ctk.CTkFrame(dd, fg_color="transparent")
        right.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ctk.CTkLabel(right, text="Qualidade", font=self._f_label,
                     text_color=MUTED, anchor="w").pack(fill="x", pady=(0, 4))
        self._qual_menu = ctk.CTkOptionMenu(right, values=VIDEO_QUALITIES,
                                            variable=self._quality, height=36,
                                            command=lambda _: self._on_choice_change())
        self._qual_menu.pack(fill="x")

        # Aviso de recodificação: MP4 acima de 1080p não existe no YouTube.
        # Fica fora do pack enquanto vazio, senão sobra um buraco no meio
        # do formulário.
        self._warn = ctk.CTkLabel(card, text="", font=self._f_hint,
                                  text_color=WARN, anchor="w", justify="left")
        self._wrap.append(self._warn)

        # ── Trecho ──
        self._section(card, "Trecho")
        ctk.CTkSwitch(card, text="Baixar só um trecho", variable=self._want_clip,
                      font=self._f_label, command=self._refresh_clip).pack(anchor="w")

        clip = ctk.CTkFrame(card, fg_color="transparent")
        clip.pack(fill="x", pady=(10, 0))
        clip.columnconfigure((0, 1), weight=1, uniform="clip")
        self._clip_start_e = ctk.CTkEntry(clip, textvariable=self._clip_start,
                                          height=36, placeholder_text="Início  1:23:45")
        self._clip_start_e.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self._clip_end_e = ctk.CTkEntry(clip, textvariable=self._clip_end,
                                        height=36, placeholder_text="Fim  1:24:15")
        self._clip_end_e.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        # Medido em 08/08/2026: trecho de 30 s em 4K levou 6m40s (230 KiB/s),
        # enquanto o video inteiro em 720p veio em 29 s (12 MiB/s). O modo
        # trecho entrega o download ao ffmpeg, que usa uma conexao so e
        # ignora o concurrent_fragment_downloads.
        self._clip_warn = ctk.CTkLabel(
            card, text="Este modo usa uma conexão só e não mostra porcentagem, "
                       "apenas o tempo decorrido. É bem mais lento por megabyte: "
                       "para 4K costuma compensar baixar o vídeo inteiro.",
            font=self._f_hint, text_color=WARN, anchor="w", justify="left")
        self._clip_warn.pack(fill="x", pady=(8, 0))
        self._wrap.append(self._clip_warn)
        self._refresh_clip()

        # ── Legenda ──
        self._section(card, "Legenda")
        ctk.CTkCheckBox(card, text="Baixar legenda automática (português)",
                        variable=self._want_subs, font=self._f_label).pack(anchor="w")
        dica_sub = ctk.CTkLabel(card, text="Salva um .vtt com tempo por palavra e um "
                                           ".txt já limpo ao lado do vídeo. Baixa um "
                                           "idioma só, depois do vídeo — se falhar, o "
                                           "vídeo não se perde.",
                                font=self._f_hint, text_color=MUTED, anchor="w",
                                justify="left")
        dica_sub.pack(fill="x", pady=(6, 0))
        self._wrap.append(dica_sub)

        # ── Nome ──
        self._section(card, "Nome do arquivo")
        name_row = ctk.CTkFrame(card, fg_color="transparent")
        name_row.pack(fill="x")
        ctk.CTkEntry(name_row, textvariable=self._filename, height=38,
                     placeholder_text="deixe em branco para usar o título original"
                     ).pack(side="left", fill="x", expand=True)
        self._ext = ctk.CTkLabel(name_row, text=".mkv", font=self._f_label,
                                 text_color=MUTED, width=54)
        self._ext.pack(side="left", padx=(8, 0))

        # ── Pasta ──
        self._section(card, "Salvar em")
        dest_row = ctk.CTkFrame(card, fg_color="transparent")
        dest_row.pack(fill="x", pady=(0, 10))
        ctk.CTkEntry(dest_row, textvariable=self._dest, height=38
                     ).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(dest_row, text="Escolher", width=86, height=38,
                      command=self._choose_folder).pack(side="left", padx=(8, 0))

        self._on_choice_change()

    def _section(self, parent, text):
        ctk.CTkLabel(parent, text=text, font=self._f_label, text_color=MUTED,
                     anchor="w").pack(fill="x", pady=(18, 6))

    def _refresh_wrap(self, event):
        """Faz o texto corrido acompanhar a largura da janela."""
        largura = max(220, event.width - 24)
        for lbl in self._wrap:
            lbl.configure(wraplength=largura)
        # O título do preview divide a linha com a miniatura
        self._pv_title.configure(wraplength=max(120, largura - THUMB_SIZE[0] - 60))

    def _build_preview(self, parent):
        """Cartao do video. Fica escondido ate ter o que mostrar."""
        self._preview = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=10)

        self._thumb = ctk.CTkLabel(self._preview, text="", width=THUMB_SIZE[0],
                                   height=THUMB_SIZE[1], fg_color=THUMB_BG,
                                   corner_radius=6)
        self._thumb.pack(side="left", padx=10, pady=10)

        info = ctk.CTkFrame(self._preview, fg_color="transparent")
        info.pack(side="left", fill="both", expand=True, padx=(2, 12), pady=10)

        self._pv_title = ctk.CTkLabel(info, text="", font=self._f_label,
                                      anchor="w", justify="left", wraplength=240)
        self._pv_title.pack(fill="x")
        self._pv_meta = ctk.CTkLabel(info, text="", font=self._f_hint,
                                     text_color=MUTED, anchor="w", justify="left")
        self._pv_meta.pack(fill="x", pady=(4, 0))

    # ── Preview ─────────────────────────────────────────────────────────────

    def _schedule_preview(self):
        """Adia a busca ate o usuario parar de digitar."""
        if self._preview_after is not None:
            self.after_cancel(self._preview_after)
            self._preview_after = None

        url = self._url.get().strip()
        self._preview_seq += 1           # invalida qualquer resposta em voo
        if not url:
            self._preview.pack_forget()
            return

        self._show_preview("Buscando informações...", "", None)
        self._preview_after = self.after(
            PREVIEW_DEBOUNCE_MS, lambda: self._fetch_preview(url, self._preview_seq))

    def _fetch_preview(self, url, seq):
        self._preview_after = None
        threading.Thread(target=self._preview_worker, args=(url, seq),
                         daemon=True).start()

    def _preview_worker(self, url, seq):
        """Roda fora da thread da janela: sao ~1,5 s de rede."""
        try:
            opts = {"quiet": True, "no_warnings": True, "skip_download": True,
                    "noplaylist": True}
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception:
            self._post(seq, lambda: self._show_preview(
                "Não consegui ler esse link.",
                "Confira se o endereço está completo e se o vídeo é público.", None))
            return

        titulo = info.get("title") or "(sem título)"
        canal  = info.get("uploader") or info.get("channel") or ""
        dur    = info.get("duration_string") or human_time(info.get("duration"))
        ao_vivo = info.get("is_live") or info.get("was_live")

        partes = [p for p in (canal, dur) if p]
        if ao_vivo:
            partes.append("live")
        meta = "  ·  ".join(partes)

        imagem = None
        thumb_url = info.get("thumbnail")
        if thumb_url:
            try:
                with urllib.request.urlopen(thumb_url, timeout=10) as r:
                    bruto = r.read()
                # A miniatura vem em 16:9 quase sempre, mas nao sempre —
                # o fit corta em vez de espremer.
                imagem = ImageOps.fit(Image.open(io.BytesIO(bruto)).convert("RGB"),
                                      THUMB_SIZE, Image.LANCZOS)
            except Exception:
                imagem = None            # sem miniatura o cartao ainda serve

        self._post(seq, lambda: self._preview_ready(titulo, meta, imagem))

    def _post(self, seq, fn):
        """So aplica na tela se a URL ainda for a mesma daquela busca."""
        def aplicar():
            if seq == self._preview_seq:
                fn()
        self._post_ui(aplicar)

    def _preview_ready(self, titulo, meta, imagem):
        self._show_preview(titulo, meta, imagem)
        # Ja que o titulo veio, aproveita — mas sem passar por cima do
        # que o usuario tenha digitado.
        if not self._filename.get().strip():
            self._filename.set(safe_filename(titulo))

    def _show_preview(self, titulo, meta, imagem):
        self._pv_title.configure(text=titulo)
        self._pv_meta.configure(text=meta)
        if imagem is None:
            self._thumb_ref = None
            self._thumb.configure(image=None, text="")
        else:
            self._thumb_ref = ctk.CTkImage(light_image=imagem, dark_image=imagem,
                                           size=THUMB_SIZE)
            self._thumb.configure(image=self._thumb_ref, text="")
        if not self._preview.winfo_ismapped():
            # `after` e obrigatorio: sem ele o pack joga o cartao para o
            # fim da fila de empacotamento, ou seja, la embaixo do
            # formulario em vez de logo abaixo do campo da URL.
            self._preview.pack(fill="x", pady=(10, 0), after=self._url_row)

    # ── Helpers de UI ───────────────────────────────────────────────────────

    def _refresh_dropdowns(self):
        if self._mode.get() == MODE_VIDEO:
            self._fmt_menu.configure(values=VIDEO_FORMATS)
            self._fmt.set("MKV")
            self._qual_menu.configure(values=VIDEO_QUALITIES)
        else:
            self._fmt_menu.configure(values=AUDIO_FORMATS)
            self._fmt.set("MP3")
            self._qual_menu.configure(values=AUDIO_QUALITIES)
        self._quality.set("Melhor qualidade")
        self._on_choice_change()

    def _on_choice_change(self):
        self._ext.configure(text=f".{self._fmt.get().lower()}")
        texto = self._warning_text()
        self._warn.configure(text=texto)
        if texto and not self._warn.winfo_ismapped():
            self._warn.pack(fill="x", pady=(8, 0), after=self._warn_anchor)
        elif not texto and self._warn.winfo_ismapped():
            self._warn.pack_forget()

    def _warning_text(self):
        """Avisa quando a combinação escolhida obrigaria a recodificar."""
        if self._mode.get() != MODE_VIDEO or self._fmt.get().upper() != "MP4":
            return ""
        res = RES_MAP.get(self._quality.get())
        if res is None or int(res) > MP4_MAX_HEIGHT:
            return ("MP4 usa H.264, que o YouTube só oferece até 1080p. Nessa "
                    "qualidade o download cai para 1080p. Para 4K sem "
                    "recodificar, escolha MKV.")
        return ""

    def _refresh_clip(self):
        ligado = self._want_clip.get()
        estado = "normal" if ligado else "disabled"
        self._clip_start_e.configure(state=estado)
        self._clip_end_e.configure(state=estado)
        self._clip_warn.configure(text_color=WARN if ligado else MUTED)

    def _paste_url(self):
        try:
            self._url.set(self.clipboard_get().strip())
        except Exception:
            pass

    def _choose_folder(self):
        path = filedialog.askdirectory(initialdir=self._dest.get())
        if path:
            self._dest.set(path.replace("/", "\\"))

    def _set_status(self, msg, color=MUTED):
        self._status.configure(text=msg, text_color=color)

    # ── Download ────────────────────────────────────────────────────────────

    def _start_download(self):
        url = self._url.get().strip()
        if not url:
            messagebox.showwarning("Atenção", "Cole o link do vídeo primeiro.")
            return

        dest = self._dest.get().strip()
        if not os.path.isdir(dest):
            messagebox.showerror("Erro", "Pasta de destino não encontrada.")
            return

        # Valida o trecho antes de comecar, para nao descobrir no meio
        if self._want_clip.get():
            if download_range_func is None:
                messagebox.showerror(
                    "Erro", "Sua versão do yt-dlp não suporta baixar trecho.\n"
                            "Atualize com:  pip install -U yt-dlp")
                return
            try:
                start = parse_time(self._clip_start.get())
                end   = parse_time(self._clip_end.get())
            except ValueError as e:
                messagebox.showerror("Erro", str(e))
                return
            if start is None or end is None:
                messagebox.showwarning("Atenção", "Preencha início e fim do trecho.")
                return
            if end <= start:
                messagebox.showwarning("Atenção", "O fim precisa ser depois do início.")
                return

        self._dl_btn.configure(state="disabled", text="Baixando…")
        self._bar.set(0)
        self._phase     = "Baixando trecho" if self._want_clip.get() else "Iniciando"
        self._t0        = time.time()
        self._last_hook = 0.0
        self._running   = True
        self._set_status(f"{self._phase}…")
        self._tick()
        threading.Thread(target=self._download, args=(url, dest), daemon=True).start()

    def _tick(self):
        """Mostra o tempo decorrido enquanto ninguem reporta progresso.

        Sem isto, o modo trecho parece travado: o ffmpeg baixa por
        minutos a fio sem que o progress_hook seja chamado uma unica vez.
        """
        if not self._running:
            return
        if time.time() - self._last_hook > 2.0:
            self._set_status(f"{self._phase}…  {human_time(time.time() - self._t0)}")
        self.after(1000, self._tick)

    def _hook(self, d):
        self._last_hook = time.time()   # cala o relogio enquanto ha progresso
        if d["status"] == "downloading":
            done   = d.get("downloaded_bytes", 0)
            total  = d.get("total_bytes") or d.get("total_bytes_estimate")
            frag_i = d.get("fragment_index")
            frag_n = d.get("fragment_count")
            speed  = d.get("_speed_str", "").strip()
            eta    = d.get("_eta_str", "").strip()

            # Em VOD de live o tamanho total costuma nao existir. Antes de
            # cair para "sem porcentagem", tenta a contagem de fragmentos.
            if total:
                pct = min(done / total, 1.0)
            elif frag_i and frag_n:
                pct = min(frag_i / frag_n, 1.0)
            else:
                pct = None

            if pct is None:
                # Sem como estimar: mostra o que ja veio, sem barra falsa.
                self._post_ui(lambda: self._set_status(
                    f"Baixando…  {human_bytes(done)}  {speed}"))
            else:
                extra = f"  ETA {eta}" if eta else ""
                self._post_ui(lambda: self._bar.set(pct))
                self._post_ui(lambda: self._set_status(
                    f"Baixando…  {pct * 100:.0f}%  {speed}{extra}"))

        elif d["status"] == "finished":
            self._phase = "Juntando faixas"
            self._post_ui(lambda: self._bar.set(1.0))
            self._post_ui(lambda: self._set_status("Juntando faixas…"))

    def _build_opts(self, dest):
        fmt     = self._fmt.get().lower()
        quality = self._quality.get()

        opts = {
            "outtmpl": self._out_template(dest),
            "progress_hooks": [self._hook],
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            # Live longa: sem isso o download de 30 GB arrasta e nao
            # sobrevive a uma oscilacao da conexao.
            "concurrent_fragment_downloads": CONCURRENT_FRAGMENTS,
            "retries": 10,
            "fragment_retries": 10,
            "continuedl": True,
        }

        # A legenda NAO entra aqui de proposito: vai numa passada separada,
        # depois do video, para que um erro nela nao derrube o download.

        if self._want_clip.get():
            start = parse_time(self._clip_start.get())
            end   = parse_time(self._clip_end.get())
            opts["download_ranges"] = download_range_func(None, [(start, end)])
            # Sem isso o corte vai para o quadro-chave mais proximo e o
            # comeco do trecho sai quebrado.
            opts["force_keyframes_at_cuts"] = True

        if self._mode.get() != MODE_VIDEO:
            kbps  = {"320 kbps": "320", "192 kbps": "192",
                     "128 kbps": "128"}.get(quality, "0")
            codec = {"mp3": "mp3", "aac": "aac", "wav": "wav",
                     "ogg": "vorbis"}.get(fmt, "mp3")
            opts.update({
                "format": "bestaudio/best",
                "postprocessors": [{"key": "FFmpegExtractAudio",
                                    "preferredcodec": codec,
                                    "preferredquality": kbps}],
            })
            return opts

        # ── Video ──
        # Nada de FFmpegVideoConvertor aqui: converter para MP4
        # recodificaria a live inteira. Escolhendo o codec certo para cada
        # container, o ffmpeg so troca a embalagem (remux), em segundos.
        res = RES_MAP.get(quality)

        if fmt == "mp4":
            # H.264 entra em MP4 sem recodificar, mas o YouTube so tem
            # H.264 ate 1080p — entao o teto cai para 1080p mesmo se
            # pedirem mais.
            limit = min(int(res), MP4_MAX_HEIGHT) if res else MP4_MAX_HEIGHT
            video = f"bestvideo[vcodec^=avc1][height<={limit}]"
            fallback = f"best[ext=mp4][height<={limit}]/best[height<={limit}]"
            yt_fmt = f"{video}+bestaudio[ext=m4a]/{fallback}"
        else:
            # MKV e WebM aceitam VP9/AV1 direto — e aqui que o 4K passa
            # sem perder nada.
            video = f"bestvideo[height<={res}]" if res else "bestvideo"
            yt_fmt = f"{video}+bestaudio/best"

        opts.update({"format": yt_fmt, "merge_output_format": fmt})
        return opts

    def _out_template(self, dest):
        name = safe_filename(self._filename.get().strip())
        return os.path.join(dest, f"{name}.%(ext)s" if name else "%(title)s.%(ext)s")

    # ── Legenda (passada separada) ──────────────────────────────────────────

    def _pick_subtitle_lang(self, url):
        """Descobre que legenda em portugues existe e escolhe UMA.

        Devolve (codigo, e_manual). Legenda feita por gente ganha da
        automatica. Sem nada em portugues, devolve (None, False).
        """
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True,
                               "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)

        for source, is_manual in ((info.get("subtitles") or {}, True),
                                  (info.get("automatic_captions") or {}, False)):
            for code in SUB_PREFERENCE:
                if code in source:
                    return code, is_manual
            for code in source:                 # qualquer outra variante de pt
                if code.lower().startswith("pt"):
                    return code, is_manual
        return None, False

    def _fetch_subtitle(self, url, dest):
        """Baixa UMA legenda e gera o .txt limpo. Devolve um aviso curto."""
        lang, is_manual = self._pick_subtitle_lang(url)
        if not lang:
            return "Nenhuma legenda em português disponível."

        opts = {
            "outtmpl": self._out_template(dest),
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "writesubtitles": is_manual,
            "writeautomaticsub": not is_manual,
            "subtitleslangs": [lang],       # um so — era aqui que dava o 429
            "subtitlesformat": "vtt",
            "retries": 3,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            base = os.path.splitext(ydl.prepare_filename(info))[0]

        vtt = f"{base}.{lang}.vtt"
        if not os.path.exists(vtt):
            return f"Legenda '{lang}' foi pedida, mas o arquivo não apareceu."

        origem = "manual" if is_manual else "automática"
        try:
            n = vtt_to_text(vtt, f"{base}.{lang}.txt")
            return f"Legenda {origem} ({lang}) salva — {n} linhas no .txt."
        except Exception as e:
            return f"Legenda {origem} ({lang}) salva, mas o .txt falhou: {e}"

    def _download(self, url, dest):
        try:
            with yt_dlp.YoutubeDL(self._build_opts(dest)) as ydl:
                ydl.download([url])
        except Exception as e:
            self._post_ui(lambda: self._on_error(str(e)))
            return

        # Daqui para baixo o video ja esta no disco. Problema de legenda
        # vira aviso, nao erro — foi o que derrubou o primeiro teste.
        nota = ""
        if self._want_subs.get():
            self._phase = "Buscando legenda"
            self._post_ui(lambda: self._set_status("Buscando legenda…"))
            try:
                nota = self._fetch_subtitle(url, dest)
            except Exception as e:
                nota = f"O vídeo foi salvo, mas a legenda falhou:\n{e}"
            if self._want_clip.get() and nota.startswith("Legenda"):
                nota += "\n(A legenda cobre a live inteira, não só o trecho.)"

        self._post_ui(lambda: self._on_success(nota))

    def _on_success(self, nota=""):
        self._running = False
        self._bar.set(1.0)
        self._set_status(f"Concluído em {human_time(time.time() - self._t0)}.", SUCCESS)
        self._dl_btn.configure(state="normal", text="Baixar")
        msg = f"Arquivo salvo em:\n{self._dest.get()}"
        if nota:
            msg += f"\n\n{nota}"
        messagebox.showinfo("Pronto!", msg)

    def _on_error(self, msg):
        self._running = False
        self._bar.set(0)
        self._set_status("Erro no download.", ERROR)
        self._dl_btn.configure(state="normal", text="Baixar")
        messagebox.showerror("Erro", f"Não foi possível baixar.\n\n{msg}")


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("green")
    LiveGrab().mainloop()

"""Gera o icone do LiveGrab: anel de progresso com seta no miolo.

Desenha em 16x o tamanho final e reduz — e a unica forma de conseguir
borda suave, porque o ImageDraw do Pillow nao tem antialiasing.

O .ico leva dois desenhos diferentes: o completo (degrade, anel de 75%)
nos tamanhos grandes, e um simplificado (anel inteiro, tracos grossos)
de 32px para baixo, onde o detalhe vira mancha.
"""
from PIL import Image, ImageDraw

SS = 16                      # supersampling: 64 unidades de desenho -> 1024 px
U = lambda v: v * SS         # converte a unidade do SVG (viewBox 64) em pixel
CANVAS = U(64)

BG_TL, BG_BR = (58, 61, 66), (23, 24, 27)        # #3A3D42 -> #17181B
ARC_A, ARC_B = (12, 122, 82), (75, 235, 164)     # #0C7A52 -> #4BEBA4
SMALL_BG, SMALL_GREEN = (30, 31, 34), (44, 201, 133)


def diagonal_gradient(size, c1, c2, corner="tl-br"):
    """Degrade diagonal. Monta pequeno e amplia: o resultado e identico
    a calcular pixel a pixel, e nao precisa de numpy."""
    n = 64
    g = Image.new("RGB", (n, n))
    px = g.load()
    for y in range(n):
        for x in range(n):
            t = (x + y) / (2 * (n - 1)) if corner == "tl-br" else (x + (n - 1 - y)) / (2 * (n - 1))
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(c1, c2))
    return g.resize((size, size), Image.BICUBIC)


def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size - 1, size - 1), radius, fill=255)
    return m


def ring_mask(size, cx, cy, r, width, start=None, end=None, cap=False):
    """Mascara de um anel — inteiro, ou o arco entre start e end.

    `r` e o raio da LINHA DE CENTRO do traco. O Pillow desenha o contorno
    para dentro da caixa, entao a caixa vai a r + width/2 — sem isso as
    pontas redondas, que sao posicionadas em r, saltam para fora do anel.

    O arc() tambem corta as pontas em reta; os circulos nas extremidades
    sao o equivalente ao stroke-linecap redondo do SVG.
    """
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    rb = r + width / 2
    box = (cx - rb, cy - rb, cx + rb, cy + rb)
    if start is None:
        d.ellipse(box, outline=255, width=round(width))
        return m
    d.arc(box, start, end, fill=255, width=round(width))
    if cap:
        import math
        for ang in (start, end):
            ex = cx + r * math.cos(math.radians(ang))
            ey = cy + r * math.sin(math.radians(ang))
            h = width / 2
            d.ellipse((ex - h, ey - h, ex + h, ey + h), fill=255)
    return m


def stroke(draw, pts, width, fill=255):
    """Linha com ponta e junta redondas — o ImageDraw nao tem linejoin."""
    draw.line(pts, fill=fill, width=round(width), joint="curve")
    h = width / 2
    for x, y in pts:
        draw.ellipse((x - h, y - h, x + h, y + h), fill=fill)


def arrow_mask(size, width, top=21, tip=39.5, half=8.5):
    """Seta para baixo: haste + chevron.

    A cabeca e aberta de proposito (`half` maior que a metade da haste):
    fechada demais, as duas diagonais encostam na haste e a ponta vira
    uma mancha solida quando o icone e reduzido.
    """
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    cx = U(32)
    stroke(d, [(cx, U(top)), (cx, U(tip))], width)
    stroke(d, [(cx - U(half), U(tip - half)), (cx, U(tip)), (cx + U(half), U(tip - half))], width)
    return m


def desenho_completo():
    """256/128/64/48 px: degrade, anel de 75%, seta branca."""
    img = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    bg = diagonal_gradient(CANVAS, BG_TL, BG_BR).convert("RGBA")
    img.paste(bg, (0, 0), rounded_mask(CANVAS, U(15)))

    cx = cy = U(32)
    r, w = U(20), U(6)

    trilho = Image.new("RGBA", (CANVAS, CANVAS), (255, 255, 255, 26))   # 10%
    img.paste(trilho, (0, 0), ring_mask(CANVAS, cx, cy, r, w))

    # 75% do circulo, comecando no topo e girando no sentido horario
    arco = diagonal_gradient(CANVAS, ARC_A, ARC_B, "bl-tr").convert("RGBA")
    img.paste(arco, (0, 0), ring_mask(CANVAS, cx, cy, r, w, -90, 180, cap=True))

    branco = Image.new("RGBA", (CANVAS, CANVAS), (255, 255, 255, 255))
    img.paste(branco, (0, 0), arrow_mask(CANVAS, U(4.5)))
    return img


def desenho_medio():
    """32 px: sem degrade, anel inteiro e tracos mais grossos."""
    img = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    fundo = Image.new("RGBA", (CANVAS, CANVAS), SMALL_BG + (255,))
    img.paste(fundo, (0, 0), rounded_mask(CANVAS, U(13)))

    verde = Image.new("RGBA", (CANVAS, CANVAS), SMALL_GREEN + (255,))
    img.paste(verde, (0, 0), ring_mask(CANVAS, U(32), U(32), U(18), U(8)))

    branco = Image.new("RGBA", (CANVAS, CANVAS), (255, 255, 255, 255))
    img.paste(branco, (0, 0), arrow_mask(CANVAS, U(6), top=23, tip=40, half=8))
    return img


def desenho_minimo():
    """24 e 16 px: o anel nao cabe mais — sobra so o verde e a seta.

    Nesse tamanho anel, miolo e fundo somam tres camadas em 16 pixels:
    tudo vira uma bolinha esverdeada. Inverter (fundo verde, seta branca)
    e o que mantem o icone reconhecivel na barra de tarefas.
    """
    img = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    fundo = Image.new("RGBA", (CANVAS, CANVAS), SMALL_GREEN + (255,))
    img.paste(fundo, (0, 0), rounded_mask(CANVAS, U(12)))

    branco = Image.new("RGBA", (CANVAS, CANVAS), (255, 255, 255, 255))
    img.paste(branco, (0, 0), arrow_mask(CANVAS, U(8), top=18, tip=44, half=11))
    return img


def main(destino):
    completo, medio, minimo = desenho_completo(), desenho_medio(), desenho_minimo()

    # Que desenho entra em cada tamanho do .ico
    PLANO = [(256, completo), (128, completo), (64, completo), (48, completo),
             (32, medio), (24, minimo), (16, minimo)]

    camadas = [origem.resize((px, px), Image.LANCZOS) for px, origem in PLANO]
    camadas[0].save(destino, format="ICO",
                    sizes=[(i.width, i.height) for i in camadas],
                    append_images=camadas[1:])

    completo.resize((256, 256), Image.LANCZOS).save(destino.replace(".ico", "_256.png"))

    # Tira de conferencia: como fica em cada tamanho, lado a lado
    tira_px = [256, 64, 48, 32, 24, 16]
    escolha = dict(PLANO)
    tira = Image.new("RGBA", (sum(tira_px) + 20 * len(tira_px), 256), (36, 36, 36, 255))
    x = 10
    for px in tira_px:
        tira.alpha_composite(escolha[px].resize((px, px), Image.LANCZOS), (x, (256 - px) // 2))
        x += px + 20
    tira.save(destino.replace(".ico", "_tira.png"))

    with Image.open(destino) as ico:
        print("tamanhos no .ico:", sorted(ico.info["sizes"]))


if __name__ == "__main__":
    import sys
    main(sys.argv[1])

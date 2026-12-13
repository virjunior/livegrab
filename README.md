# LiveGrab

**Baixa vídeo ou áudio de live com janela, sem linha de comando.** Feito para **VOD de
live**: vídeo de horas, em 4K, com opção de pegar só um trecho e de baixar a legenda
automática junto. Usa o yt-dlp, que funciona com o YouTube e com mais de mil outros sites.

![Tela do LiveGrab](assets/tela.png)

> Status: **em desenvolvimento.** O download, o trecho avulso e a legenda funcionam.
> Próximos passos: um player para marcar o trecho assistindo ao vídeo, e o `.exe` com
> ícone próprio. Há um bug conhecido de layout: os campos "Nome do arquivo" e "Salvar em"
> ficam fora da área visível em telas baixas.

## O que ele faz

- Cola o link e mostra o **preview** (miniatura, título, canal e duração) antes de baixar.
- **Vídeo** em MKV, MP4 ou WebM, até 4K. **Áudio** em MP3, AAC, WAV ou OGG.
- **Baixar só um trecho**: informe início e fim (`1:23:45`).
- **Legenda automática**: salva o `.vtt` (com tempo por palavra) e um `.txt` limpo, com
  uma fala por linha e `[hh:mm:ss]` na frente.

## Decisões técnicas

Cada uma veio de um bug real:

| Decisão | Por quê |
| --- | --- |
| **MKV como padrão, sem recodificar** | Em 4K o YouTube só entrega VP9/AV1, que o MKV aceita direto. Converter para MP4 recodificava a live inteira; agora o arquivo é só reembalado, em segundos |
| **Progresso por fragmento** | Em VOD de live o tamanho total vem vazio. O código antigo fazia `total or 1` e a barra pulava para 100% no primeiro pedaço |
| **Nenhuma thread toca a janela** | As threads enfileiram funções e o laço do Tk executa. Chamar a interface de outra thread funcionava por sorte e quebrava com *"main thread is not in main loop"* |
| **Legenda depois do vídeo, um idioma só** | Pedir `pt.*` casava pt, pt-orig e pt-PT, baixava repetido e levava HTTP 429. Separada, uma falha na legenda não derruba o vídeo |
| **`.vtt` para `.txt` sem repetição** | A legenda automática rola na tela e repete cada frase. O `.txt` guarda só a primeira aparição |
| **Relógio próprio no modo trecho** | Nesse modo o yt-dlp passa o trabalho ao ffmpeg e para de reportar progresso. Sem o relógio, a janela parecia travada |
| **`force_keyframes_at_cuts`** | Sem isso, o começo do trecho sai quebrado |

**Medido:** a live inteira em 720p baixou em 29 s. Um trecho de 30 s em 4K levou ~6 min,
porque o modo trecho usa uma conexão só. Para 4K, quase sempre compensa baixar tudo.

## Rodar

Requisitos: Python 3 (com "Add Python to PATH") e ffmpeg (`winget install ffmpeg`).

Dê dois cliques em `instalar_e_rodar.bat`: ele instala o que falta (yt-dlp,
CustomTkinter, Pillow) e abre o app. Para gerar o `.exe`, use `gerar_exe.bat`.

## Tecnologias

Python · CustomTkinter · yt-dlp · ffmpeg · Pillow · PyInstaller

## Licença

MIT

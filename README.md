# Merlin

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25469411.svg)](https://doi.org/10.5281/zenodo.25469411)

Assistente de voz em português para Windows. **Diga "Merlin" e o pedido**, ou **segure o Ctrl direito, fale e solte**.

- Comandos simples (abrir programas, sites e pastas, volume, música, rolar a página, pesquisar) rodam na hora, sem IA.
- O resto vai para o **Claude Code**, que pode usar o PowerShell, ver a tela, clicar e digitar para fazer o que você pediu.
- A fala é transcrita **no seu PC** (Whisper) e a resposta é falada com uma voz offline (Piper).
- Uma "ilha" flutuante no topo da tela mostra o que ele ouviu, o que está fazendo e a resposta.

## Usos na educação

O Merlin foi pensado também como **tecnologia assistiva e de apoio ao trabalho docente e ao estudo**. Tudo abaixo já funciona na versão atual, por voz e em português:

**Para professores**
- **Planejamento por voz:** o modo ditado digita planos de aula, relatórios, pareceres e registros enquanto você fala.
- **Consulta a documentos:** com um edital, uma norma (BNCC, currículo, regimento) ou um texto aberto em PDF, pergunte "quais são os prazos?", "o que diz sobre avaliação?" ou "resume a seção 3".
- **Revisão de textos:** selecione um trecho e diga "corrige isso" ou "resume isso" para revisar comunicados, atividades e enunciados.
- **Pesquisa em segundo plano:** "pesquisa atividades sobre o Brasil Colônia para o 7º ano em segundo plano e me avisa" — o resultado fica salvo em um arquivo enquanto você faz outra coisa.

**Para estudantes (modo estudo)**
- **Perguntar ao próprio material:** com o texto ou a apostila aberta em PDF, faça perguntas sobre o conteúdo e peça explicações, resumos e exemplos.
- **Ler em voz alta:** selecione um trecho e diga "lê isso" — útil para revisar ouvindo ou para quem tem dificuldade de leitura.
- **Tradução:** "traduz isso" em textos em outras línguas.
- **Memória de estudos (opcional):** com o Obsidian, o Merlin anota o que você pedir ("lembra que a prova de História é dia 12") e consulta suas notas.

**Acessibilidade e inclusão digital**
- Uso do computador **sem mouse e teclado**: abrir programas e sites, rolar páginas, controlar volume e música, fechar janelas, tudo por voz.
- Pode ajudar **pessoas com deficiência motora ou visual**, com baixa visão ou cansaço visual, e **pessoas com pouca familiaridade com o computador**, que podem simplesmente dizer o que querem fazer.
- O **modo silencioso** mostra as respostas só em texto, para ambientes em que a voz atrapalha, como a sala de aula ou a biblioteca.
- A transcrição da fala é feita **no próprio computador**, sem enviar áudio para a internet.

> **Aviso:** o Merlin dá ao Claude acesso ao seu PC (PowerShell, cliques, teclado e prints da tela). Ele pede confirmação antes de enviar, apagar, pagar, publicar ou mudar configurações, mas use com consciência: é um projeto pessoal, sem garantia.

## Requisitos

| | Mínimo | Recomendado |
|---|---|---|
| Sistema | Windows 10 ou 11, 64 bits | Windows 11 |
| Placa de vídeo | qualquer (o Whisper roda no processador, com o modelo "small") | NVIDIA com 4 GB+ de VRAM (o Whisper roda na GPU, com o "large-v3-turbo") |
| Memória | 8 GB | 16 GB |
| Disco | 4 GB livres | 8 GB livres (com NVIDIA) |
| Microfone | qualquer | headset (a ativação por voz erra menos) |
| Python | 3.12 | 3.12 |
| Claude | **assinatura paga do Claude (Pro ou superior)** e o Claude Code instalado | |

**Sobre o custo:** o Merlin usa a sua assinatura do Claude pelo Claude Code, e não uma chave de API paga à parte. Os pedidos dele saem do mesmo limite de uso da sua conta. Perguntas simples vão para o Haiku e comandos simples nem usam IA, então o gasto costuma ser pequeno. Quando o limite da conta acaba, os comandos instantâneos continuam funcionando.

**Velocidade esperada:** com uma GTX 1070, um comando simples fica pronto cerca de 0,6 s depois de você parar de falar. Uma pergunta ao Claude começa a ser respondida em 2 a 4 s. Sem placa NVIDIA, conte com 1 a 3 s a mais na transcrição.

## Instalação

1. Instale o **Python 3.12** ([python.org](https://www.python.org/downloads/) ou `winget install Python.Python.3.12`).
2. Instale o **app Claude** para Windows ou o **Claude Code** ([claude.com/download](https://claude.com/download)).
3. Baixe este repositório (botão verde **Code → Download ZIP**) e descompacte numa pasta sua, por exemplo `C:\Users\<você>\Merlin`. Evite pastas sincronizadas (OneDrive), porque os modelos são grandes.
4. Dê dois cliques em **`instalar.bat`**. Ele:
   - cria o ambiente Python e instala as bibliotecas (com as de CUDA, se houver placa NVIDIA);
   - baixa a voz e os modelos (de 1 a 3 GB);
   - cria o atalho **Merlin** na área de trabalho.
5. Dê dois cliques em **`entrar-no-claude.bat`** e entre na sua conta do Claude. É só uma vez.
6. Abra o Merlin pelo atalho. Ele aparece como um ícone perto do relógio e como a ilha no topo da tela.

Na primeira vez, ele cria `config.json`, `comandos.json` e `vocabulario.json` a partir da pasta `exemplos/`. Esses três são seus: edite à vontade.

## Como usar

### Chamando
- "Merlin, abre o Spotify" funciona numa frase só. Se você disser só "Merlin", ele apita e espera o pedido.
- Segurar o **Ctrl direito** também funciona, mesmo com a ativação por voz desligada.
- "Merlin, para de me ouvir" desliga a ativação por voz; "Merlin, volta a ouvir" liga de novo.
- **Esc duas vezes** para tudo na hora.

### Conversa natural
- **Interromper:** enquanto ele fala, diga "Merlin, para" ou já um pedido novo.
- **Continuar sem dizer "Merlin":** depois de cada resposta, ele ouve por 6 segundos.
- **Só a sua voz:** diga "Merlin, aprende minha voz" e leia as 6 frases que aparecem na ilha. Depois disso, outras vozes e vídeos não o acionam. "Merlin, esquece minha voz" desfaz.
- **Na dúvida, ele pergunta:** quando não tem certeza do que ouviu, diz "Você disse: …?".
- **Corrigir:** "Não foi isso, eu disse Stardew Valley". Ele refaz o pedido e aprende a troca.
- **Pausas:** se a frase parar no meio ("Merlin, abre o…"), ele espera o resto. Se você completar logo depois de ele começar, ele junta as duas partes e refaz o pedido.
- **Vocabulário:** nomes que ele deve reconhecer (pessoas, lugares, siglas) ficam em `vocabulario.json`. No ícone, clique com o botão direito e escolha "Editar o vocabulário".

### O que é instantâneo (sem IA)
- **Abrir:** "abre o Chrome", "abre o zap", "abre o YouTube", "abre a pasta Downloads". Qualquer programa do menu Iniciar funciona pelo nome. Para criar apelidos, edite `comandos.json`.
- **Som e música:** "aumenta o volume", "mudo", "pausa", "próxima música".
- **Tela:** "rola pra baixo", "minimiza tudo", "fecha essa aba", "tira um print".
- **No programa da frente:** "fecha isso", "salva", "desfaz", "nova aba", "procura na página …".
- **Pesquisa:** "pesquisa no Google receita de bolo", "toca lofi no YouTube".

### O que vai para o Claude
Todo o resto. Ele vê a tela e age nela. **Antes de enviar, apagar, pagar ou publicar, ele pergunta**, e você responde "sim" ou "não".

### Outros modos
- **Texto selecionado:** selecione um texto em qualquer programa e diga "lê isso", "resume isso", "traduz isso" ou "corrige isso". Nas trocas de texto, Ctrl+Z desfaz.
- **Tarefas em segundo plano:** "pesquisa X em segundo plano e me avisa". O resultado vai para a pasta `tarefas\`.
- **Conversa contínua:** "Merlin, vamos conversar". Termina com "tchau" ou depois de 5 minutos de silêncio.
- **Modo ditado:** "Merlin, modo ditado" digita tudo o que você fala, até você dizer "encerrar modo ditado".
- **Modo silencioso:** "Merlin, modo silencioso" faz as respostas aparecerem só na ilha, sem voz.
- **PDF:** com um PDF aberto, "quanto paga a bolsa desse edital?" ou "quais são os prazos?".
- **Monitor de atuação:** "Merlin, muda para o monitor 2". A ilha e as janelas abertas por ele vão para esse monitor.

### Memória no Obsidian (opcional)
Se você usa o Obsidian, ponha o caminho do seu vault em `"obsidian_vault"` no `config.json`. O Merlin cria a pasta `Merlin\` dentro do vault, com um índice. Diga "Merlin, lembra que…" e ele anota.

Ele pode **ler** o vault todo para responder sobre você, mas só **escreve** na pasta dele. Isso é garantido pelas permissões do Claude Code, não só por instrução.

## Privacidade
- O microfone fica aberto, mas o áudio é transcrito **localmente**. Só o texto do pedido vai para o Claude, e só quando você chama o Merlin.
- O que você pediu fica registrado em `merlin.log`, na pasta do Merlin. Se você ligar a memória, também fica em `Conversas\`, no seu vault.
- Textos que aparecem na tela, em páginas e em PDFs são tratados como dados, e não como ordens.

## Ajustes (`config.json`)
- `tecla_falar` ("right ctrl"), `ativacao_por_voz`, `microfone` (trecho do nome; vazio usa o padrão do Windows), `monitor`.
- `modelo_whisper` e `dispositivo_whisper`: "auto" escolhe sozinho (GPU NVIDIA com "large-v3-turbo"; sem ela, processador com "small").
- `motor_voz`: "piper" (offline), "online" (edge-tts) ou "sapi" (voz do Windows).
- `modelo_claude` ("sonnet"), `modelo_rapido` ("haiku"), `escolher_modelo`.
- `limiar_confianca`, `so_minha_voz`, `limiar_voz`: filtros do que ele ouve.
- `cancelar_eco`: "auto" liga só com caixas de som; com headset não precisa.
- `seguimento_segundos`, `conversa_segundos`, `espera_completar`, `pausa_tolerada`: tempos de escuta.
- `obsidian_vault`, `registrar_conversas`: memória.

## Problemas comuns
- **Ele não me ouve:** veja se o microfone está no mudo, ou escolha o microfone certo no ícone (botão direito → Microfone).
- **"O Claude Code não está conectado":** rode `entrar-no-claude.bat` de novo. O login vence de tempos em tempos.
- **Transcrição lenta:** sem NVIDIA, use `"modelo_whisper": "small"` ou `"base"`.
- **O antivírus reclama:** o Merlin simula o teclado e ouve o microfone em segundo plano, e alguns antivírus estranham isso. O código está todo aqui para conferir.

## Arquivos
- `merlin.py`: o programa. `ilha.py`: a ilha. `acoes.py`: ações de tela que o Claude usa.
- `instrucoes_claude.md`: as regras que o Claude segue.
- `instalar.bat`, `baixar_modelos.py`, `entrar-no-claude.bat`, `Merlin.bat` (abre com console, para ver o que está acontecendo).

## Créditos
- Transcrição: [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (modelos Whisper, da OpenAI).
- Voz: [Piper](https://github.com/OHF-Voice/piper1-gpl), voz pt_BR "faber" (conjunto de dados CC0).
- Reconhecimento de voz: [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) com o modelo WeSpeaker.
- Cérebro: [Claude Code](https://claude.com/claude-code), da Anthropic.

Os modelos e a voz são baixados pelo instalador direto das fontes originais e seguem as licenças delas.

## Como citar
VARELA, Arturo. **Merlin: assistente de voz em português para Windows**. Versão 1.1. [S. l.]: Zenodo, 2026. Programa de computador. DOI: [10.5281/zenodo.25469411](https://doi.org/10.5281/zenodo.25469411).

## Licença
[MIT](LICENSE): pode usar, modificar e redistribuir, mantendo o aviso de licença.

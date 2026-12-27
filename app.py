# APP DA BATIDA LEVE - VERSÃO 1
# Registra uma batida sem feridos e põe por escrito o que os dois combinaram.
# Não usa IA, não usa chaves e não grava nada em arquivo ou banco de dados.

import base64
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from html import escape
from io import BytesIO

import streamlit as st
from fpdf import FPDF
from PIL import Image, ImageChops, ImageOps

st.set_page_config(page_title="App da Batida", page_icon="🚗", layout="centered")

# ------------------------------------------------------------
# 1. CONFIGURAÇÕES (cores e listas)
# ------------------------------------------------------------
AZUL = "#0A4A8F"
AZUL_CLARO = "#DCEAF9"
TINTA = "#0B1E33"
AMARELO = "#FFC700"
AMARELO_CLARO = "#FFF1B8"
CINZA_TEXTO = "#4A5868"
CINZA_BORDA = "#7C8896"
MINUTOS_RASCUNHO = 30

FOTOS = ["Dano no carro 1", "Dano no carro 2", "Placa do carro 1", "Placa do carro 2"]
QUEM_PAGA = [
    "Motorista 1 paga o carro 2",
    "Motorista 2 paga o carro 1",
    "Cada um paga o seu",
]

# ------------------------------------------------------------
# 2. MEMÓRIA DO APP
# ------------------------------------------------------------
def dados_vazios():
    return {
        "ferido": None, "seguro": None,
        "nome1": "", "fone1": "", "placa1": "", "nome2": "", "fone2": "", "placa2": "",
        "local": "", "data": None, "hora": "", "relato": "",
        "quem": 0, "sabe_valor": 0, "valor": 0.0, "prazo": None, "extra": "",
    }


@st.cache_resource
def rascunhos():
    """Guarda as respostas por pouco tempo, caso o celular recarregue a página."""
    return {}


def guardar_rascunho():
    codigo = st.session_state.get("rascunho")
    if not codigo:
        codigo = secrets.token_urlsafe(16)
        st.session_state.rascunho = codigo
        limpeza = threading.Timer(
            MINUTOS_RASCUNHO * 60, rascunhos().pop, args=(codigo, None)
        )
        limpeza.daemon = True
        limpeza.start()
        st.session_state.rascunho_ate = time.time() + MINUTOS_RASCUNHO * 60
    if time.time() < st.session_state.rascunho_ate:
        rascunhos()[codigo] = {
            "etapa": st.session_state.etapa,
            "dados": st.session_state.dados,
            "ate": st.session_state.rascunho_ate,
        }
        st.query_params["r"] = codigo


def apagar_rascunho():
    rascunhos().pop(st.session_state.pop("rascunho", None), None)
    if "r" in st.query_params:
        del st.query_params["r"]


def iniciar_memoria():
    if "etapa" in st.session_state:
        return
    st.session_state.etapa = "inicio"
    st.session_state.dados = dados_vazios()
    st.session_state.fotos = {}
    st.session_state.assinaturas = {}
    st.session_state.contador = 0
    codigo = st.query_params.get("r")
    salvo = rascunhos().get(codigo) if codigo else None
    if salvo:
        st.session_state.etapa = salvo["etapa"]
        st.session_state.dados = salvo["dados"]
        st.session_state.rascunho = codigo
        st.session_state.rascunho_ate = salvo["ate"]
        st.session_state.voltou = True
    elif codigo:
        del st.query_params["r"]


def ir_para(etapa):
    st.session_state.etapa = etapa
    st.session_state.contador += 1
    st.session_state.pop("voltou", None)
    if etapa not in ("assinar", "pronto"):
        # Mudou o texto? As assinaturas antigas deixam de valer.
        st.session_state.assinaturas = {}
        st.session_state.vez_assina = st.session_state.get("vez_assina", 0) + 1
    if etapa in ("inicio", "pronto"):
        apagar_rascunho()
    st.rerun()


def recomecar():
    st.session_state.dados = dados_vazios()
    st.session_state.fotos = {}
    for chave in ("par_ferido", "par_seguro"):
        st.session_state.pop(chave, None)
    ir_para("inicio")


def so_registro():
    """Com seguro, o app faz só o registro dos fatos, sem acordo."""
    return st.session_state.dados["seguro"] == 1


# ------------------------------------------------------------
# 3. TEXTOS DO DOCUMENTO
# ------------------------------------------------------------
def agora():
    return datetime.now(timezone(timedelta(hours=-3)))


def reais(valor):
    texto = f"{valor:,.2f}"
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def ler_valor(texto):
    """Entende 420, 420,50 e 1.180,00. Devolve None se não for um valor."""
    texto = texto.replace("R$", "").replace(" ", "")
    if not texto:
        return 0.0
    if "," in texto or re.fullmatch(r"\d{1,3}(\.\d{3})+", texto):
        texto = texto.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,7}(\.\d{1,2})?", texto):
        return None
    return float(texto)


def dia(data):
    return data.strftime("%d/%m/%Y")


def titulo_do_documento():
    return "Registro de batida de trânsito" if so_registro() else "Acordo sobre batida de trânsito"


def frase_do_combinado():
    d = st.session_state.dados
    if d["quem"] == 2:
        frase = "Cada motorista paga o conserto do próprio veículo."
    else:
        paga, recebe = ("1", "2") if d["quem"] == 0 else ("2", "1")
        quem_paga, quem_recebe = d[f"nome{paga}"], d[f"nome{recebe}"]
        if d["sabe_valor"] == 0:
            frase = (f"{quem_paga} paga {reais(d['valor'])} a {quem_recebe} "
                     f"até {dia(d['prazo'])}.")
        else:
            limite = f", até o limite de {reais(d['valor'])}" if d["valor"] else ""
            frase = (f"{quem_paga} paga o conserto do veículo de placa {d[f'placa{recebe}']}, "
                     f"de {quem_recebe}, conforme orçamento{limite}. "
                     f"Prazo: {dia(d['prazo'])}.")
    if d["extra"]:
        frase += f"\nTambém combinaram: {d['extra']}"
    return frase


def partes_do_documento():
    """Devolve o documento como lista de (título, texto)."""
    d = st.session_state.dados
    hora = f", por volta de {d['hora']}" if d["hora"] else ""
    partes = [
        ("Motorista 1", f"{d['nome1']}\nCelular: {d['fone1']}\nPlaca: {d['placa1']}"),
        ("Motorista 2", f"{d['nome2']}\nCelular: {d['fone2']}\nPlaca: {d['placa2']}"),
        ("A batida", f"Data: {dia(d['data'])}{hora}\nLocal: {d['local']}\n"
                     f"O que aconteceu: {d['relato']}\nNão houve feridos."),
    ]
    if so_registro():
        partes.append(("Alcance deste registro",
                       "Este documento só descreve os fatos. Não é reconhecimento de culpa "
                       "nem acordo de pagamento."))
    else:
        partes.append(("O combinado", frase_do_combinado()))
        partes.append(("Alcance deste acordo",
                       "Trata só dos danos nos veículos descritos aqui. Não trata de lesões "
                       "pessoais. Os dois declaram que leram e concordam."))
    return partes


# ------------------------------------------------------------
# 4. FOTOS, ASSINATURAS E PDF
# ------------------------------------------------------------
def preparar_foto(arquivo):
    """Gira, reduz e converte a foto para caber bem no PDF."""
    foto = ImageOps.exif_transpose(Image.open(arquivo))
    foto.thumbnail((1200, 1200))
    if foto.mode in ("RGBA", "LA", "P"):
        foto = foto.convert("RGBA")
        fundo = Image.new("RGB", foto.size, "white")
        fundo.paste(foto, mask=foto.split()[-1])
        foto = fundo
    saida = BytesIO()
    foto.convert("RGB").save(saida, "JPEG", quality=82)
    return saida.getvalue()


def limpar(texto):
    """Troca símbolos que a letra do PDF não conhece."""
    trocas = {"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-",
              "…": "...", "•": "-", "\u00a0": " "}
    for de, para in trocas.items():
        texto = texto.replace(de, para)
    texto = texto.encode("latin-1", "ignore").decode("latin-1")
    return re.sub(r" +([,.])", r"\1", texto)


def ler_assinatura(desenho):
    """Transforma o desenho em imagem. Devolve None se estiver vazio."""
    inicio = "data:image/png;base64,"
    if not desenho or not desenho.startswith(inicio):
        return None
    try:
        imagem = Image.open(BytesIO(base64.b64decode(desenho[len(inicio):]))).convert("RGB")
    except Exception:
        return None
    area = ImageChops.difference(imagem, Image.new("RGB", imagem.size, "white")).getbbox()
    if not area or (area[2] - area[0]) < 40:
        return None
    saida = BytesIO()
    imagem.crop(area).save(saida, "PNG")
    return saida.getvalue()


def criar_pdf():
    d = st.session_state.dados
    pdf = FPDF(format="A4")
    pdf.set_margins(22, 18, 22)
    pdf.set_auto_page_break(True, margin=16)
    pdf.set_title(titulo_do_documento())
    pdf.add_page()

    def escrever(texto, tamanho=11, negrito=False, altura=5.4, depois=3):
        pdf.set_font("Helvetica", "B" if negrito else "", tamanho)
        pdf.multi_cell(0, altura, limpar(texto), align="L",
                       new_x="LMARGIN", new_y="NEXT")
        pdf.ln(depois)

    escrever(titulo_do_documento(), 16, True, 8, 3)
    for titulo, texto in partes_do_documento():
        if pdf.will_page_break(20):
            pdf.add_page()
        escrever(titulo, 12, True, depois=0.5)
        escrever(texto)

    # Assinaturas lado a lado
    if pdf.will_page_break(52):
        pdf.add_page()
    escrever("Assinaturas", 12, True, depois=1)
    alto = pdf.get_y()
    for n, x in ((1, 22), (2, 109)):
        if n in st.session_state.assinaturas:
            pdf.image(BytesIO(st.session_state.assinaturas[n]), x=x, y=alto,
                      w=72, h=22, keep_aspect_ratio=True)
        pdf.line(x, alto + 24, x + 78, alto + 24)
        pdf.set_xy(x, alto + 25)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(78, 5, limpar(f"{d[f'nome{n}']}\nCPF: {'_' * 26}"), align="L")
    pdf.set_xy(22, alto + 44)

    if not so_registro():
        if pdf.will_page_break(40):
            pdf.add_page()
        escrever("Testemunhas (dão mais força ao acordo)", 12, True, depois=1)
        for n in (1, 2):
            escrever(f"{n}. Nome: {'_' * 38}  CPF: {'_' * 20}", 10, altura=7, depois=0)
            escrever(f"    Assinatura: {'_' * 46}", 10, altura=7, depois=1)
    escrever(f"Documento gerado em {agora().strftime('%d/%m/%Y às %H:%M')} (horário de Brasília).", 9)

    # Fotos: duas por página
    lista = [n for n in FOTOS if n in st.session_state.fotos]
    for ordem, nome in enumerate(lista):
        if ordem % 2 == 0:
            pdf.add_page()
        else:
            pdf.set_y(152)
        escrever(f"Foto: {nome}", 12, True, depois=0)
        pdf.image(BytesIO(st.session_state.fotos[nome]), x=22, y=pdf.get_y() + 1,
                  w=166, h=118, keep_aspect_ratio=True)
    return bytes(pdf.output())


@st.cache_resource
def peca_assinatura():
    """Quadro para assinar com o dedo."""
    return st.components.v2.component(
        "quadro_assinatura",
        html="""<div class="quadro"><canvas></canvas><span>Assine aqui com o dedo</span></div>
                <button type="button">Limpar</button>""",
        css="""
        .quadro { position: relative; height: 150px; }
        canvas { width: 100%; height: 150px; box-sizing: border-box; background: #FFFFFF;
                 border: 2px solid #0A4A8F; border-radius: 10px; touch-action: none; display: block; }
        span { position: absolute; inset: 0; display: flex; align-items: center;
               justify-content: center; color: #4A5868; font: 16px sans-serif; pointer-events: none; }
        button { background: none; border: 0; color: #0A4A8F; font: 600 16px sans-serif;
                 text-decoration: underline; min-height: 44px; padding: 0 4px; }
        """,
        js="""
        export default function (peca) {
            const raiz = peca.parentElement;
            const tela = raiz.querySelector("canvas");
            const dica = raiz.querySelector("span");
            tela.enviar = (valor) => peca.setStateValue("desenho", valor);
            if (tela.dataset.pronta) return;
            tela.dataset.pronta = "sim";
            const caneta = tela.getContext("2d");
            const limpar = () => {
                tela.width = Math.max(tela.clientWidth, 300) * 2;
                tela.height = 300;
                caneta.fillStyle = "#FFFFFF";
                caneta.fillRect(0, 0, tela.width, tela.height);
                caneta.strokeStyle = "#0B1E33";
                caneta.lineWidth = 5;
                caneta.lineCap = caneta.lineJoin = "round";
            };
            let riscando = false, comecou = false;
            const ponto = (e) => {
                const r = tela.getBoundingClientRect();
                return [(e.clientX - r.left) * tela.width / r.width,
                        (e.clientY - r.top) * tela.height / r.height];
            };
            tela.addEventListener("pointerdown", (e) => {
                if (!comecou) { limpar(); comecou = true; }
                riscando = true;
                dica.style.display = "none";
                tela.setPointerCapture(e.pointerId);
                caneta.beginPath();
                caneta.moveTo(...ponto(e));
                e.preventDefault();
            });
            tela.addEventListener("pointermove", (e) => {
                if (!riscando) return;
                caneta.lineTo(...ponto(e));
                caneta.stroke();
            });
            const soltar = () => {
                if (!riscando) return;
                riscando = false;
                tela.enviar(tela.toDataURL("image/png"));
            };
            tela.addEventListener("pointerup", soltar);
            tela.addEventListener("pointercancel", soltar);
            raiz.querySelector("button").addEventListener("click", () => {
                limpar();
                comecou = true;
                dica.style.display = "flex";
                tela.enviar("");
            });
        }
        """,
    )


@st.cache_resource
def peca_enviar():
    """Botão que abre o menu de compartilhar do celular (WhatsApp, e-mail...)."""
    return st.components.v2.component(
        "enviar_pdf",
        html="""<button type="button" hidden>Enviar ao outro motorista</button><p hidden></p>""",
        css="""
        button { width: 100%; min-height: 54px; border-radius: 10px; border: 2px solid #FFFFFF;
                 background: transparent; color: #FFFFFF; font: 700 18px sans-serif; }
        p { color: #FFFFFF; font: 15px sans-serif; margin: 8px 0 0; }
        """,
        js="""
        export default function (peca) {
            const botao = peca.parentElement.querySelector("button");
            const aviso = peca.parentElement.querySelector("p");
            const bytes = Uint8Array.from(atob(peca.data.pdf), (c) => c.charCodeAt(0));
            const arquivo = new File([bytes], peca.data.nome, { type: "application/pdf" });
            const pode = navigator.canShare && navigator.canShare({ files: [arquivo] });
            botao.hidden = !pode;
            botao.onclick = async () => {
                try {
                    await navigator.share({ files: [arquivo], title: "Batida de trânsito" });
                } catch (erro) {
                    if (erro.name === "AbortError") return;
                    aviso.textContent = "Não consegui abrir o envio. Use Baixar PDF e mande o arquivo.";
                    aviso.hidden = false;
                }
            };
        }
        """,
    )


# ------------------------------------------------------------
# 5. APARÊNCIA
# ------------------------------------------------------------
def aplicar_visual():
    escura = st.session_state.etapa in ("inicio", "pronto")
    fundo = AZUL if escura else "#FFFFFF"
    letra = "#FFFFFF" if escura else TINTA
    st.markdown(f"""<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600;700;800&display=swap');
:root {{ color-scheme: light; }}
.stApp {{ background: {fundo} !important; color: {letra} !important; }}
.stApp p, .stApp label, .stApp h1, .stApp h2, .stApp input, .stApp textarea,
.stApp button, .stApp li, .bloco {{ font-family: Barlow, sans-serif !important; }}
header[data-testid="stHeader"] {{ background: transparent !important; }}
header[data-testid="stHeader"], header[data-testid="stHeader"] * {{ pointer-events: none !important; }}
header[data-testid="stHeader"] button, header[data-testid="stHeader"] button * {{ pointer-events: auto !important; }}
[data-testid="stMainBlockContainer"] {{ max-width: 480px; padding: 3.2rem 1.4rem 3rem; }}
[data-testid="stHeaderActionElements"], [data-testid="InputInstructions"] {{ display: none !important; }}
/* Textos dos campos */
[data-testid="stWidgetLabel"] p {{ color: {letra} !important; font-size: 1rem !important; font-weight: 600 !important; }}
/* Caixas de digitação */
.stApp input, .stApp textarea {{
    font-size: 16px !important; color: {TINTA} !important;
    -webkit-text-fill-color: {TINTA} !important; background: #FFFFFF !important;
}}
.stApp input::placeholder, .stApp textarea::placeholder {{ color: #6B717A !important; -webkit-text-fill-color: #6B717A !important; }}
.stApp [data-baseweb="input"], .stApp [data-baseweb="base-input"], .stApp [data-baseweb="textarea"],
.stApp [data-baseweb="select"] > div,
[data-testid="stDateInputField"], [data-testid="stSelectbox"] [role="group"], [data-testid="stSelectbox"] button {{
    background: #FFFFFF !important; color: {TINTA} !important; border-color: {CINZA_BORDA} !important;
}}
[data-testid="stDateInputField"] * {{ color: {TINTA} !important; }}
[data-testid="stSelectbox"] button {{ border: 0 !important; }}
[data-testid="stForm"] {{ border: 0 !important; padding: 0 !important; }}
/* Opções em cartões */
[role="radiogroup"] {{ gap: 8px !important; width: 100%; }}
[data-testid="stElementContainer"]:has([data-testid="stRadio"]), [data-testid="stRadio"], [data-testid="stRadio"] > div,
[role="radiogroup"] > div {{ width: 100% !important; }}
[role="radiogroup"] label {{
    width: 100%; margin: 0 !important; padding: 10px 14px !important; min-height: 46px;
    border: 2px solid #D3D6DA; border-radius: 10px; align-items: center; background: #FFFFFF;
}}
[role="radiogroup"] label:has(input:checked) {{ border-color: {AMARELO if escura else AZUL}; background: {AMARELO if escura else AZUL_CLARO}; }}
[role="radiogroup"] label p {{ color: {TINTA} !important; font-weight: 600; }}
[role="radiogroup"] label div:has(+ [data-testid="stMarkdownContainer"]) {{ display: none !important; }}
[data-testid="stCheckbox"] label > span + div {{ border: 2px solid {TINTA} !important; background-color: {TINTA} !important; }}
[data-testid="stCheckbox"] label:has(input:not(:checked)) > span + div {{ background-color: #FFFFFF !important; }}
[data-testid="stCheckbox"] label {{ min-height: 40px; align-items: center; }}
[data-testid="stCheckbox"] label p {{ color: {TINTA} !important; font-size: 1rem; }}
/* Perguntas com duas respostas, lado a lado */
[class*="st-key-par_"] [role="radiogroup"] {{ display: grid !important; grid-template-columns: 1fr 1fr; }}
/* Botões */
div.stButton, div.stDownloadButton, [data-testid="stFormSubmitButton"],
[data-testid="stElementContainer"]:has(div.stButton),
[data-testid="stElementContainer"]:has(div.stDownloadButton),
[data-testid="stElementContainer"]:has([data-testid="stFormSubmitButton"]) {{ width: 100% !important; }}
div.stButton button, div.stDownloadButton button, [data-testid="stFormSubmitButton"] button {{
    width: 100% !important; min-height: 54px; border-radius: 10px !important;
    background: transparent !important; border: 2px solid {letra} !important;
}}
div.stButton button p, div.stDownloadButton button p, [data-testid="stFormSubmitButton"] button p {{
    font-size: 1.12rem !important; font-weight: 700 !important; color: {letra} !important;
}}
.stApp div button[data-testid="stBaseButton-primary"], .stApp div button[data-testid="stBaseButton-primaryFormSubmit"] {{
    background: {AMARELO} !important; border-color: {AMARELO} !important;
}}
.stApp div button[data-testid="stBaseButton-primary"] p, .stApp div button[data-testid="stBaseButton-primaryFormSubmit"] p {{
    color: {TINTA} !important;
}}
/* Envio de fotos em português */
[data-testid="stFileUploaderDropzone"] {{ background: #FFFFFF !important; border: 1px dashed {CINZA_BORDA} !important; padding: 8px !important; min-height: 0 !important; }}
[data-testid="stFileUploaderDropzoneInstructions"] {{ display: none !important; }}
[data-testid="stFileUploaderDropzone"] button {{
    width: 100% !important; min-height: 46px; background: #FFFFFF !important;
    border: 2px solid {TINTA} !important; border-radius: 8px !important; font-size: 0 !important;
}}
[data-testid="stFileUploaderDropzone"] button * {{ display: none !important; }}
[data-testid="stFileUploaderDropzone"] button::after {{
    content: "Escolher foto"; font-size: 1rem; font-weight: 700; color: {TINTA};
}}
/* Peças do app */
[data-testid="stMarkdownContainer"]:has(> .bloco) {{ margin-bottom: 0 !important; }}
.titulo {{ font-size: 1.9rem; line-height: 1.1; font-weight: 800; margin: 4px 0 6px; }}
.titulo.grande {{ font-size: 2.4rem; }}
.texto {{ font-size: 1.1rem; line-height: 1.45; }}
.barra {{ display: flex; gap: 6px; }}
.barra div {{ flex: 1; height: 7px; border-radius: 4px; background: #E1E6EC; }}
.barra .feita {{ background: {AZUL}; }}
.frase {{ background: {AZUL_CLARO}; color: {TINTA}; border-radius: 10px; padding: 12px 14px; line-height: 1.45; overflow-wrap: anywhere; }}
.sub {{ color: {AMARELO if escura else TINTA}; }}
.sub {{ font-size: 1.15rem; font-weight: 700; margin: 10px 0 4px; }}
.aviso {{ background: {AMARELO_CLARO}; color: {TINTA}; border-radius: 10px; padding: 12px 14px; line-height: 1.4; }}
.miudo {{ font-size: 0.9rem; line-height: 1.4; color: {'#E1ECF8' if escura else CINZA_TEXTO}; }}
.foto-nome {{ font-size: 1.08rem; font-weight: 700; margin-top: 6px; }}
.papel {{ background: #FFFFFF; color: {TINTA}; border-radius: 6px; padding: 16px 18px; line-height: 1.45; font-size: 0.95rem; overflow-wrap: anywhere; }}
.lista {{ margin: 0; padding-left: 20px; line-height: 1.5; }}
</style>""", unsafe_allow_html=True)


def bloco(classe, conteudo):
    st.markdown(f'<div class="bloco {classe}">{conteudo}</div>', unsafe_allow_html=True)


def barra(etapa):
    etapas = ["motoristas", "batida", "combinado", "assinar"]
    if so_registro():
        etapas.remove("combinado")
    feitas = etapas.index(etapa) + 1
    bloco("barra", "".join(
        f'<div class="{"feita" if n < feitas else ""}"></div>' for n in range(len(etapas))
    ))


def ajudante_da_tela():
    """Abre cada etapa no topo e protege a digitação se a internet oscilar."""
    codigo = f"""<script>
        const pagina = window.parent.document;
        if (pagina.body.dataset.tela !== "{st.session_state.contador}") {{
            pagina.body.dataset.tela = "{st.session_state.contador}";
            [pagina.querySelector('[data-testid="stMain"]'), pagina.documentElement, pagina.body]
                .forEach((alvo) => {{ if (alvo) alvo.scrollTop = 0; }});
        }}
        // Abre o teclado de números nos campos de valor e de celular
        const teclado = () => {{
            pagina.querySelectorAll('input[aria-label*="(R$)"]').forEach((c) => {{ c.inputMode = "decimal"; }});
            pagina.querySelectorAll('input[aria-label*="Celular"]').forEach((c) => {{ c.inputMode = "tel"; }});
        }};
        teclado();
        new MutationObserver((mudancas) => {{
            mudancas.forEach((m) => {{
                if (m.type === "attributes" && m.target.matches("textarea, input") && m.target.disabled)
                    m.target.disabled = false;
            }});
            teclado();
        }}).observe(pagina.body, {{ subtree: true, childList: true, attributes: true, attributeFilter: ["disabled"] }});
        </script>"""
    if hasattr(st, "iframe"):
        st.iframe(codigo, height=1)
    else:
        import streamlit.components.v1 as componentes
        componentes.html(codigo, height=1)


# ------------------------------------------------------------
# 6. TELAS
# ------------------------------------------------------------
CARROS = f"""<svg viewBox="0 0 342 110" width="100%" role="img" aria-label="Dois carros após uma batida leve">
<rect x="0" y="92" width="342" height="4" fill="#FFFFFF"/>
<path d="M22 80 V62 Q22 54 32 52 L56 48 L74 28 H124 L144 50 Q160 52 160 64 V80 Z" fill="#FFFFFF"/>
<path d="M66 48 L80 35 H98 V48 Z M104 35 H121 L133 48 H104 Z" fill="{AZUL}"/>
<circle cx="56" cy="82" r="12" fill="{TINTA}"/><circle cx="132" cy="82" r="12" fill="{TINTA}"/>
<path d="M182 80 V64 Q182 52 198 50 L218 28 H268 L286 48 L310 52 Q320 54 320 62 V80 Z" fill="{AMARELO}"/>
<path d="M209 48 L221 35 H238 V48 Z M244 35 H262 L276 48 H244 Z" fill="{AZUL}"/>
<circle cx="210" cy="82" r="12" fill="{TINTA}"/><circle cx="286" cy="82" r="12" fill="{TINTA}"/>
<path d="M171 24 V40 M158 30 L164 42 M184 30 L178 42" stroke="#FFFFFF" stroke-width="4" stroke-linecap="round" fill="none"/>
</svg>"""


def pergunta(titulo, campo, opcoes):
    """Pergunta em cartões que lembra a resposta ao trocar de tela."""
    d = st.session_state.dados
    chave = f"par_{campo}" if len(opcoes) == 2 else f"lista_{campo}"
    if chave not in st.session_state and d[campo] is not None:
        st.session_state[chave] = d[campo]
    opcao_inicial = {} if chave in st.session_state else {"index": None}
    d[campo] = st.radio(titulo, range(len(opcoes)), key=chave,
                        format_func=lambda i: opcoes[i], **opcao_inicial)
    return d[campo]


def tela_inicio():
    bloco("", CARROS.replace("\n", ""))
    bloco("titulo", "Bateu de leve? Deixe o combinado por escrito.")
    bloco("texto", "Um celular só, os dois motoristas juntos, cerca de 3 minutos.")
    ferido = pergunta("Alguém se machucou?", "ferido", ["Não", "Sim"])
    if ferido == 1:
        bloco("aviso", "<strong>Pare aqui e ligue 192 (SAMU) ou 193 (Bombeiros).</strong> "
                       "Este app é só para batidas sem feridos.")
        return
    seguro = pergunta("Algum dos carros tem seguro ou proteção?", "seguro", ["Não", "Sim"])
    if ferido == 0 and seguro is not None:
        if seguro == 1:
            bloco("aviso", "<strong>Ligue para a seguradora antes de combinar pagamento.</strong> "
                           "Alguns contratos exigem autorização. Aqui faremos só o registro dos "
                           "fatos, sem dizer de quem é a culpa.")
        else:
            bloco("aviso", "Tirem os carros da pista e fiquem em local seguro antes de continuar.")
        if st.button("Fazer só o registro" if seguro == 1 else "Fazer o acordo", type="primary"):
            ir_para("motoristas")
    bloco("miudo", "Sem cadastro. O app não grava seus dados: o rascunho some em até "
                   f"{MINUTOS_RASCUNHO} minutos.")


def tela_motoristas():
    d = st.session_state.dados
    barra("motoristas")
    bloco("titulo", "Quem são os motoristas?")
    bloco("miudo", "Confiram o nome na CNH um do outro.")
    with st.form("form_motoristas", enter_to_submit=False):
        novo = {}
        for n in ("1", "2"):
            bloco("sub", f"Motorista {n}")
            novo[f"nome{n}"] = st.text_input(f"Nome completo do motorista {n}",
                                             value=d[f"nome{n}"], max_chars=80)
            novo[f"fone{n}"] = st.text_input(f"Celular do motorista {n}",
                                             value=d[f"fone{n}"], max_chars=20,
                                             placeholder="Ex.: (51) 99999-0000")
            novo[f"placa{n}"] = st.text_input(f"Placa do carro {n}",
                                              value=d[f"placa{n}"], max_chars=8)
        seguir = st.form_submit_button("Continuar", type="primary")
    if seguir:
        d.update({c: v.strip() for c, v in novo.items()})
        problemas = []
        for n in ("1", "2"):
            d[f"placa{n}"] = re.sub(r"[^A-Z0-9]", "", d[f"placa{n}"].upper())
            if len(d[f"nome{n}"].split()) < 2:
                problemas.append(f"nome e sobrenome do motorista {n}")
            if len(re.sub(r"\D", "", d[f"fone{n}"])) < 10:
                problemas.append(f"celular com DDD do motorista {n}")
            if len(d[f"placa{n}"]) < 6:
                problemas.append(f"placa do carro {n}")
        if not problemas and d["placa1"] == d["placa2"]:
            problemas.append("as placas, que estão iguais")
        if problemas:
            st.error("Confira: " + ", ".join(problemas) + ".")
        else:
            ir_para("batida")
    if st.button("Voltar"):
        ir_para("inicio")


def tela_batida():
    d = st.session_state.dados
    if d["data"] is None:
        d["data"], d["hora"] = agora().date(), agora().strftime("%H:%M")
    barra("batida")
    bloco("titulo", "Como foi a batida?")
    if st.session_state.get("voltou"):
        st.info("A página recarregou, mas suas respostas foram mantidas. "
                "Se já tinha escolhido fotos, escolha de novo.")
    bloco("miudo", "Fotografem só em local seguro, fora da pista.")
    for n, nome in enumerate(FOTOS):
        bloco("foto-nome", nome)
        vez = st.session_state.get(f"vez_{n}", 0)
        arquivo = st.file_uploader(nome, type=["jpg", "jpeg", "png", "webp"],
                                   key=f"foto_{n}_{vez}", label_visibility="collapsed")
        if arquivo is not None:
            try:
                st.session_state.fotos[nome] = preparar_foto(arquivo)
            except Exception:
                st.error("Não consegui abrir essa foto. Tente outra.")
            else:
                st.session_state[f"vez_{n}"] = vez + 1  # limpa o campo de envio
                st.rerun()
        if nome in st.session_state.fotos:
            st.image(st.session_state.fotos[nome], width=130)
            st.caption("✅ Foto adicionada. Para trocar, escolha outra.")

    with st.form("form_batida", enter_to_submit=False):
        local = st.text_input("Local (rua, número, cidade e estado)", value=d["local"], max_chars=160)
        data = st.date_input("Data", value=d["data"], format="DD/MM/YYYY",
                             min_value=date(2020, 1, 1), max_value=agora().date())
        hora = st.text_input("Hora aproximada", value=d["hora"], max_chars=10)
        relato = st.text_area(
            "O que aconteceu (só fatos, sem dizer de quem é a culpa)" if so_registro()
            else "O que os dois concordam que aconteceu",
            value=d["relato"], max_chars=600, height=130,
            placeholder="Ex.: O carro 1 encostou na traseira do carro 2, que estava parado "
                        "no semáforo. Danos no para-choque.")
        seguir = st.form_submit_button("Continuar", type="primary")
    if seguir:
        d.update(local=local.strip(), data=data, hora=hora.strip(), relato=relato.strip())
        faltam = [n for n, v in [("o local", d["local"]), ("a data", data),
                                 ("o que aconteceu", d["relato"])] if not v]
        if faltam:
            st.error("Falta preencher: " + ", ".join(faltam) + ".")
        else:
            ir_para("assinar" if so_registro() else "combinado")
    if st.button("Voltar"):
        ir_para("motoristas")


def tela_combinado():
    d = st.session_state.dados
    barra("combinado")
    bloco("titulo", "O que ficou combinado?")
    pergunta("Quem vai pagar?", "quem", QUEM_PAGA)
    if d["quem"] != 2:
        pergunta("Já sabem o valor?", "sabe_valor", ["Sim", "Depois do orçamento"])
    with st.form("form_combinado", enter_to_submit=False):
        valor, prazo = "", d["prazo"]
        if d["quem"] != 2:
            valor = st.text_input(
                "Valor (R$)" if d["sabe_valor"] == 0 else "Limite, se quiserem (R$)",
                value=reais(d["valor"])[3:] if d["valor"] else "", max_chars=14, placeholder="0,00")
            prazo = st.date_input("Pagar até", value=d["prazo"], format="DD/MM/YYYY",
                                  min_value=min(agora().date(), d["prazo"] or agora().date()))
        extra = st.text_area("Mais algum combinado? (opcional)", value=d["extra"], max_chars=300,
                             height=90, placeholder="Ex.: Pagamento por Pix, em duas vezes.")
        seguir = st.form_submit_button("Continuar", type="primary")
    if seguir:
        lido = ler_valor(valor)
        d.update(valor=lido or 0.0, prazo=prazo, extra=extra.strip())
        if lido is None:
            st.error("Confira o valor. Exemplo: 800,00")
        elif d["quem"] != 2 and d["sabe_valor"] == 0 and not lido:
            st.error("Informe o valor combinado.")
        elif d["quem"] != 2 and not prazo:
            st.error("Informe até quando será pago.")
        else:
            ir_para("assinar")
    if st.button("Voltar"):
        ir_para("batida")


def em_html(texto):
    return escape(texto).replace("\n", "<br>").replace("$", "&#36;")


def tela_assinar():
    d = st.session_state.dados
    barra("assinar")
    bloco("titulo", "Leiam e assinem com o dedo")
    bloco("frase", "<br><br>".join(
        f"<strong>{escape(t)}</strong><br>{em_html(x)}" for t, x in partes_do_documento()
    ))
    if so_registro():
        bloco("miudo", "No registro, a assinatura é opcional.")
    vez = st.session_state.get("vez_assina", 0)
    for n in (1, 2):
        bloco("foto-nome", f"Motorista {n}: {escape(d[f'nome{n}'])}")
        quadro = peca_assinatura()(key=f"assina_{n}_{vez}", default={"desenho": ""},
                                   on_desenho_change=lambda: None)
        imagem = ler_assinatura(quadro.desenho)
        if imagem:
            st.session_state.assinaturas[n] = imagem
        else:
            st.session_state.assinaturas.pop(n, None)
    if st.button("Gerar o documento", type="primary"):
        faltam = [f"motorista {n}" for n in (1, 2) if n not in st.session_state.assinaturas]
        if faltam and not so_registro():
            st.error("Falta a assinatura: " + " e ".join(faltam) + ".")
        else:
            ir_para("pronto")
    if st.button("Voltar e corrigir"):
        ir_para("batida" if so_registro() else "combinado")
    bloco("miudo", "Se vocês voltarem para corrigir, as assinaturas são apagadas e feitas de novo.")


def tela_pronto():
    d = st.session_state.dados
    bloco("titulo", "Registro pronto" if so_registro() else "Combinado por escrito")
    resumo = (f"<strong>{titulo_do_documento()}</strong><br>{dia(d['data'])}, "
              f"{escape(d['local'])}<br><br>")
    if not so_registro():
        resumo += f"{em_html(frase_do_combinado())}<br><br>"
    resumo += (f"Assinaturas: {len(st.session_state.assinaturas)} de 2<br>"
               f"Fotos no PDF: {len(st.session_state.fotos)}")
    bloco("papel", resumo)
    arquivo = criar_pdf()
    nome = "registro-da-batida.pdf" if so_registro() else "acordo-da-batida.pdf"
    st.download_button("Baixar PDF", arquivo, nome, "application/pdf", type="primary")
    peca_enviar()(key="enviar", data={"pdf": base64.b64encode(arquivo).decode(), "nome": nome})

    passos = ["Mandem o PDF para o outro motorista agora",
              "Abram o arquivo nos dois celulares e confiram"]
    if so_registro():
        passos.append("Liguem para a seguradora antes de combinar qualquer pagamento")
    passos.append("Façam o boletim de ocorrência. Em muitos estados, dá para fazer pela internet")
    bloco("sub", "Antes de irem embora")
    bloco("", '<ul class="lista">' + "".join(f"<li>{x}</li>" for x in passos) + "</ul>")
    if not so_registro():
        bloco("sub", "Para dar mais força ao acordo")
        bloco("", "Imprimam, assinem à caneta e peçam a assinatura de duas testemunhas. "
                  "O PDF já tem o espaço, e também a linha do CPF.")

    if st.button("Corrigir e assinar de novo"):
        ir_para("motoristas")
    if st.button("Apagar tudo e começar outro"):
        recomecar()
    bloco("miudo", "Este documento não garante o pagamento e não substitui um advogado. "
                   "Baixem o PDF antes de fechar: depois disso, não dá para recuperar.")


# ------------------------------------------------------------
# 7. LIGA O APP
# ------------------------------------------------------------
iniciar_memoria()
aplicar_visual()
{
    "inicio": tela_inicio,
    "motoristas": tela_motoristas,
    "batida": tela_batida,
    "combinado": tela_combinado,
    "assinar": tela_assinar,
    "pronto": tela_pronto,
}[st.session_state.etapa]()
if st.session_state.etapa in ("motoristas", "batida", "combinado", "assinar"):
    guardar_rascunho()
ajudante_da_tela()









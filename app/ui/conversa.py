"""Pesquisa em conversa, na barra da esquerda: o programa pergunta, um passo de cada vez, e a pessoa responde com um
clique (ou escreve). Como as perguntas do Claude: opções em botões, sempre com "Não sei" e "Outro" (que pede o texto
na caixa por baixo).

  Programa: Que tipo de material procura?
            (Automação) (Elétrico) (Mecânico) (Pneumático) (Não sei) (Outro)
  Pessoa:                                                        Elétrico
  Programa: Qual destes?  (Contactor) (Diferencial) (Disjuntor) ...
  ...
  Programa: Vou pesquisar: disjuntor 1P 16A curva C Hager · 10 unidades
            [Pesquisar] [Ver no Google] [Voltar] [Recomeçar]

"Ver no Google" abre no navegador uma pesquisa normal, já com as especificações (o programa não lê os resultados).

Escrever na caixa sem uma pergunta à espera de texto pesquisa logo esse texto, como antes.

Por agora as perguntas vêm das famílias fixas (familias.py). O Guiao é a única coisa que decide a próxima pergunta:
é aí que o motor vai entrar, sem mudar o painel.
"""
from __future__ import annotations

import copy
import threading
from typing import Callable

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ..dominio.questionario import (AEspera, com_a_unidade, Corrigido, GuiaoCorrecao, GuiaoMotor, NAO_SEI, numero,
                                    OUTRO, Pergunta, pergunta_da_quantidade, pergunta_do_tipo, Questionario, Resumo)
from ..dominio.caracteristicas import marcas_em
from ..dominio import parametros
from ..dominio.portas import MotorSobrecarregado
from ..servicos.pausa_motor import PAUSA
from ..dominio.texto import sem_acentos
from .familias import (AUTOMACAO, compor, compor_livre, ELETRICO, Familia, familia, FAMILIAS, MARCA, MARCAS_POR_TIPO,
                       PNEUMATICO)
from .theme import ACCENT_SOFT, BORDER, DANGER, icon, MUTED, SURFACE_2, TEXT, WARN

# tipos que se perguntam primeiro -> tipos das famílias fixas (o mecânico ainda não tem: pergunta-se o que é)
TIPOS = {"Automação": (AUTOMACAO,), "Elétrico": (ELETRICO,), "Mecânico": (), "Pneumático": (PNEUMATICO,)}
MAX_BOLHAS = 300  # a conversa guarda as últimas; as mais antigas saem (o histórico fica no separador Histórico)
PRAZO_MOTOR_S = 10.0  # espera máxima pelas perguntas do motor; depois seguem as fixas (a resposta tardia é ignorada)


class _Mensageiro(QObject):
    """Sinais emitidos na thread do pedido ao motor: o Qt entrega-os na thread da interface."""
    chegou = Signal(int, object)
    falhou = Signal(int, str)


def alfabetica(textos) -> list[str]:
    """Por ordem alfabética, sem contar acentos nem maiúsculas (Automação, Elétrico, Pneumático)."""
    return sorted(textos, key=sem_acentos)


# ====================================================================================================== o guião fixo
class Guiao:
    """Perguntas fixas (as famílias de familias.py): quando não há motor, ou quando ele falha."""

    def __init__(self):
        self.tipos: tuple[str, ...] | None = None  # None: ainda não se sabe; (): não sei / outro
        self.fam: Familia | None = None
        self.descricao = ""
        self.escolhas: dict[str, list[str]] = {}
        self.marcas: list[str] = []
        self.quantidade: float | None = None
        self.respondidas: set[str] = set()
        self._sem_tipo = False  # respondeu "Não sei" ao tipo: mostram-se as famílias de todos os tipos
        self._antes: list[dict] = []

    # ------------------------------------------------------------------ estado
    def no_inicio(self) -> bool:
        return not self.respondidas

    def pode_voltar(self) -> bool:
        return bool(self._antes)

    def voltar(self) -> None:
        if self._antes:
            self.__dict__.update(self._antes.pop())

    def _guardar(self) -> None:
        estado = {k: copy.deepcopy(v) for k, v in self.__dict__.items() if k != "_antes"}
        self._antes.append(estado)

    # ------------------------------------------------------------------ perguntas
    def atual(self) -> Pergunta | Resumo:
        if "tipo" not in self.respondidas:
            return pergunta_do_tipo()
        if self.fam is None and not self.descricao:
            fams = [f for f in FAMILIAS if self._sem_tipo or f.tipo in (self.tipos or ())]
            if fams and "familia" not in self.respondidas:
                return Pergunta("familia", "Qual destes?", alfabetica(f.nome for f in fams),
                                dica="Escreva o material que procura")
            return Pergunta("descricao", "Descreva o que procura (ex: cilindro de duplo efeito com amortecimento).",
                            nao_sei=False, outro=False, dica="Escreva o que procura")
        if self.fam is not None:
            for g in sorted(self.fam.grupos, key=lambda g: g.secao == MARCA):  # a marca no fim
                if g.nome not in self.respondidas:
                    return Pergunta(g.nome, f"{g.nome}?", list(g.opcoes) if g.secao != MARCA else alfabetica(g.opcoes),
                                    varias=True, dica=f"Escreva {g.nome.lower()}")
        elif "marca" not in self.respondidas and not marcas_em(self.descricao):  # o pedido já diz a marca
            tipos = self.tipos or tuple(MARCAS_POR_TIPO)
            marcas = dict.fromkeys(m for t in tipos for m in MARCAS_POR_TIPO.get(t, ()))
            return Pergunta("marca", "Marca?", alfabetica(marcas), varias=True, dica="Escreva a marca")
        if "quantidade" not in self.respondidas:
            return pergunta_da_quantidade()
        pesquisas = compor(self.fam, self.escolhas) if self.fam else compor_livre(self.descricao, self.marcas)
        return Resumo(pesquisas, self.quantidade)

    # ------------------------------------------------------------------ respostas
    def responder(self, valores: list[str], outro: str = "") -> None:
        """valores: as opções escolhidas ([] = Não sei); outro: o texto escrito em "Outro" (ou na pergunta aberta)."""
        p = self.atual()
        if not isinstance(p, Pergunta):
            return
        self._guardar()
        outro = " ".join(outro.split())
        self.respondidas.add(p.chave)
        if p.chave == "tipo":
            if outro:
                self.tipos, self.descricao = (), outro
            elif valores and valores[0] in TIPOS:
                self.tipos = TIPOS[valores[0]]
            else:
                self.tipos, self._sem_tipo = (), True
        elif p.chave == "familia":
            if outro:
                self.descricao = outro
            elif valores:
                self.fam = familia(valores[0])
        elif p.chave == "descricao":
            self.descricao = outro or " ".join(valores)
            if not self.descricao:
                self.respondidas.discard(p.chave)  # sem resposta não há o que pesquisar: pergunta outra vez
        elif p.chave == "marca":
            self.marcas = [outro] if outro else list(valores)
        elif p.chave == "quantidade":
            self.quantidade = numero(outro) if outro else (numero(valores[0]) if valores else None)
        else:  # um grupo da família
            esc = [com_a_unidade(outro, p.opcoes)] if outro else list(valores)  # 9.11: "24" com 12V DC e 24V DC
            if esc:
                self.escolhas[p.chave] = esc


def texto_da_resposta(valores: list[str], outro: str = "") -> str:
    return outro.strip() or ", ".join(valores) or NAO_SEI


# ====================================================================================================== o painel
class Fluxo(QLayout):
    """Elementos lado a lado que passam à linha seguinte quando não cabem, como as palavras de um texto."""

    def __init__(self, parent=None, espaco_h: int = 6, espaco_v: int = 6):
        super().__init__(parent)
        self._itens = []
        self._h, self._v = espaco_h, espaco_v
        self.centrado = False  # cada linha ao meio (a 1.ª pergunta de uma conversa vazia); senão, encostada à esquerda
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._itens.append(item)

    def count(self) -> int:
        return len(self._itens)

    def itemAt(self, i: int):
        return self._itens[i] if 0 <= i < len(self._itens) else None

    def takeAt(self, i: int):
        return self._itens.pop(i) if 0 <= i < len(self._itens) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, largura: int) -> int:
        return self._arrumar(QRect(0, 0, largura, 0), so_medir=True)

    def setGeometry(self, r: QRect) -> None:
        super().setGeometry(r)
        self._arrumar(r, so_medir=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        s = QSize()
        for it in self._itens:
            if not it.isEmpty():
                s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _arrumar(self, r: QRect, so_medir: bool) -> int:
        m = self.contentsMargins()
        area = r.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        linhas, linha, largura = [], [], 0  # largura: a da linha que se está a encher, com os espaços
        for it in self._itens:
            if it.isEmpty():  # escondido
                continue
            s = it.sizeHint()
            if linha and largura + self._h + s.width() > area.width():
                linhas.append((linha, largura))
                linha, largura = [], 0
            largura += (self._h if linha else 0) + s.width()
            linha.append((it, s))
        if linha:
            linhas.append((linha, largura))
        y = area.y()
        for i, (linha, largura) in enumerate(linhas):
            x = area.x() + (max(0, area.width() - largura) // 2 if self.centrado else 0)
            if not so_medir:
                for it, s in linha:
                    it.setGeometry(QRect(QPoint(x, y), s))
                    x += s.width() + self._h
            y += max(s.height() for _, s in linha) + (self._v if i < len(linhas) - 1 else 0)
        return y - r.y() + m.bottom()


def _fluxo(widgets, espaco_h: int = 6, espaco_v: int = 6, nome: str = "") -> QWidget:
    w = QWidget(objectName=nome)
    f = Fluxo(w, espaco_h, espaco_v)
    for x in widgets:
        f.addWidget(x)
    return w


class _Resposta(QLabel):
    """Uma resposta dada a uma pergunta: clicar nela volta a essa pergunta (enquanto a conversa for a mesma)."""
    clicada = Signal()

    def __init__(self, texto: str):
        super().__init__(texto, wordWrap=True, textFormat=Qt.PlainText)
        self.guiao = None
        self.profundidade = 0  # quantas respostas havia antes desta (para voltar ao estado de antes dela)
        self.ativa = False

    def ativar(self, on: bool) -> None:
        self.ativa = on
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.setToolTip("Clique para mudar esta resposta" if on else "")

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if self.ativa and e.button() == Qt.LeftButton:
            self.clicada.emit()


# a 1.ª pergunta de uma conversa vazia: um título ao centro, sem caixa à volta (não parece um campo para escrever)
ESTILO_TITULO = f"font-size: 17px; font-weight: 600; color: {TEXT}; padding: 0 6px;"


def _estilo_bolha(de_quem: str, cor: str = TEXT) -> str:
    fundo = ACCENT_SOFT if de_quem == "pessoa" else SURFACE_2
    return f"background: {fundo}; border: 1px solid {BORDER}; border-radius: 9px; padding: 6px 10px; color: {cor};"


def _ao_centro(caixa: QWidget, on: bool) -> None:
    """A pergunta (caixa.rotulo) e as suas opções: título e opções ao centro (on) ou uma mensagem normal."""
    caixa.rotulo.setStyleSheet(ESTILO_TITULO if on else _estilo_bolha("programa"))
    caixa.rotulo.setAlignment(Qt.AlignCenter if on else Qt.AlignLeft | Qt.AlignVCenter)
    for linha in caixa.findChildren(QWidget, "Opcoes"):
        linha.layout().centrado = on
        linha.layout().invalidate()


def _bolha(texto: str, de_quem: str = "programa", cor: str = TEXT, resposta: bool = False) -> QWidget:
    """Uma mensagem: as do programa à esquerda, as da pessoa à direita. resposta: a resposta a uma pergunta, que se
    pode clicar para a mudar (fica em w.rotulo)."""
    lb = _Resposta(texto) if resposta else QLabel(texto, wordWrap=True, textFormat=Qt.PlainText)
    if not resposta:
        lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
    lb.setStyleSheet(_estilo_bolha(de_quem, cor))
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    if de_quem == "pessoa":
        lay.addStretch(1)
        lay.addWidget(lb, 0)
        lb.setMaximumWidth(260)
    else:
        lay.addWidget(lb, 1)
    w.setObjectName("BolhaPessoa" if de_quem == "pessoa" else "BolhaPrograma")
    w.texto = texto
    w.rotulo = lb
    return w


def _chip(texto: str, marcavel: bool = False) -> QPushButton:
    b = QPushButton(texto, objectName="Chip", checkable=marcavel)
    b.setCursor(Qt.PointingHandCursor)
    return b


class PainelConversa(QWidget):
    pesquisar = Signal(list)  # [{"descricao", "quantidade"}]
    pede_texto = Signal(str)  # dica para a caixa de texto ("" volta à dica normal)
    ver_na_web = Signal(list)  # os textos do resumo, para uma pesquisa normal no navegador

    def __init__(self, motor: Callable[[], Callable[[dict], Questionario] | None] | None = None, na_web: str = "",
                 parent=None, guardadas: Callable[[dict], tuple[Questionario, str] | None] | None = None):
        """motor: dá (na interface) a função que pede as perguntas ao motor, ou None se não houver motor pronto; essa
        função corre fora da interface e lança uma exceção se falhar. Sem motor, as perguntas são as fixas.
        na_web: o nome do motor de pesquisa do botão "Ver no ..." do resumo ("" sem botão).
        guardadas: as perguntas que o motor já fez a um pedido igual e o dia, para quando ele falha (9.7)."""
        super().__init__(parent)
        self.motor = motor
        self.guardadas = guardadas
        self.na_web = na_web
        self._geracao = 0          # uma resposta do motor que chega depois de recomeçar ou voltar é ignorada
        self._mensageiro = _Mensageiro(self)  # traz a resposta do motor da thread dele para a interface
        self._mensageiro.chegou.connect(self._chegou)
        self._mensageiro.falhou.connect(self._falhou)
        self._prazo = QTimer(self, singleShot=True)
        self._prazo.timeout.connect(self._demorou)
        self._respostas: list[_Resposta] = []  # as respostas à vista que ainda se podem mudar
        self.guiao = self._novo_guiao()
        self.espera_texto = False
        self.ativo: QWidget | None = None          # a pergunta (ou o resumo) à espera de resposta
        self.chips: dict[str, QPushButton] = {}    # os botões da pergunta ativa, pelo texto
        self.b_continuar: QPushButton | None = None
        self.b_pesquisar: QPushButton | None = None
        self.b_na_web: QPushButton | None = None
        self.ficha: QWidget | None = None          # 9.10: como se vai comparar, no resumo
        self.destaque: QWidget | None = None       # a 1.ª pergunta, ao centro, enquanto a conversa estiver vazia

        self.area = QScrollArea()
        self.area.setObjectName("AreaConversa")
        self.area.setStyleSheet("#AreaConversa, #AreaConversa > QWidget > QWidget { background: transparent; }")
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        corpo = QWidget()
        self.coluna = QVBoxLayout(corpo)
        self.coluna.setContentsMargins(0, 0, 6, 0)
        self.coluna.setSpacing(8)
        self.coluna.addStretch(1)  # as mensagens ficam em baixo, junto da caixa de texto, como num chat
        self.coluna.addStretch(0)  # sem conversa, um espaço em baixo igual ao de cima: a 1.ª pergunta fica ao centro
        self.area.setWidget(corpo)
        # como num chat, fica sempre à vista a última mensagem (a altura só se sabe depois de o Qt arrumar tudo)
        barra = self.area.verticalScrollBar()
        barra.rangeChanged.connect(lambda _a, b: barra.setValue(b))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.area)
        self._mostrar_atual()

    # ------------------------------------------------------------------ mensagens
    def _juntar(self, w: QWidget, antes_da_pergunta: bool = False) -> None:
        """Junta uma mensagem no fim (ou antes da pergunta à espera, para ela continuar a ser a última)."""
        i = self.coluna.indexOf(self.ativo) if antes_da_pergunta and self.ativo is not None else -1
        self.coluna.insertWidget(i if i >= 0 else self.coluna.count() - 1, w)  # o último é o espaço em baixo
        while self.coluna.count() - 2 > MAX_BOLHAS:  # o espaço em cima e o espaço em baixo
            velho = self.coluna.takeAt(1).widget()
            if velho is not None:
                velho.deleteLater()
        self._centrar_se_vazia()

    def _mensagens(self) -> int:
        return self.coluna.count() - 2  # sem os espaços em cima e em baixo

    def _centrar_se_vazia(self) -> None:
        """Só com a 1.ª pergunta: ela fica ao centro, como título. À primeira mensagem passa a mensagem normal, e as
        mensagens descem como num chat."""
        vazia = self.destaque is not None and self._mensagens() <= 1
        if self.destaque is not None and not vazia:
            _ao_centro(self.destaque, False)
            self.destaque = None
        self.coluna.setStretch(self.coluna.count() - 1, 1 if vazia else 0)

    def nota(self, texto: str, papel: str = "programa") -> None:
        """Uma mensagem do programa (resultado, aviso, erro) ou da pessoa ("user"), antes da pergunta à espera."""
        if papel == "user":
            self._juntar(_bolha(texto, "pessoa"), antes_da_pergunta=True)
            return
        cor = {"aviso": WARN, "erro": DANGER}.get(papel, TEXT)
        pre = {"aviso": "Aviso: ", "erro": "Erro: "}.get(papel, "")
        self._juntar(_bolha(pre + texto, cor=cor), antes_da_pergunta=True)

    def bolhas(self) -> list[str]:
        """Os textos à vista, por ordem (para os testes e para ler a conversa)."""
        out = []
        for i in range(self.coluna.count()):
            w = self.coluna.itemAt(i).widget()
            if w is None:
                continue
            for b in [w, *w.findChildren(QWidget)]:
                if hasattr(b, "texto"):
                    out.append(b.texto)
                    break
        return out

    # ------------------------------------------------------------------ perguntas
    def _congelar(self, tirar: bool = False) -> None:
        """A pergunta respondida fica só com o texto (a resposta aparece por baixo, à direita): os botões saem.
        tirar: a mensagem sai de todo (ex: "A preparar as perguntas…" quando elas chegam)."""
        if self.ativo is not None and tirar:
            self.coluna.removeWidget(self.ativo)
            self.ativo.deleteLater()
        elif self.ativo is not None:
            for linha in self.ativo.findChildren(QWidget, "Opcoes"):
                linha.hide()
            for b in self.ativo.findChildren(QPushButton):
                b.setEnabled(False)
        self.ativo, self.chips, self.b_continuar, self.b_pesquisar = None, {}, None, None
        if self.espera_texto:
            self.espera_texto = False
            self.pede_texto.emit("")

    def _pedir(self) -> Callable[[dict], Questionario] | None:
        return self.motor() if self.motor is not None else None

    def _novo_guiao(self, texto: str = "", quantidade: float | None = None) -> Guiao | GuiaoMotor:
        return GuiaoMotor(texto, quantidade) if self._pedir() is not None else Guiao()

    def a_pensar(self) -> bool:
        return isinstance(self.guiao.atual(), AEspera)

    def _nova_geracao(self) -> int:
        """Daqui em diante, uma resposta do motor pedida antes (ou o fim do prazo dela) já não conta."""
        self._geracao += 1
        self._prazo.stop()
        return self._geracao

    def _perguntar_ao_motor(self, espera: AEspera) -> None:
        """Pede as perguntas ao motor fora da interface. Se não responder em PRAZO_MOTOR_S, seguem as fixas."""
        geracao = self._nova_geracao()
        pedir = self._pedir()
        if pedir is None:  # o motor deixou de estar pronto (ex: mudou nas definições)
            self._falhou(geracao, "nenhum motor pronto")
            return
        if PAUSA.ativa():  # sobrecarregado há pouco: não se espera por ele
            self._falhou(geracao, "o motor está sobrecarregado; volta a ser tentado daqui a uns minutos")
            return
        mensageiro = self._mensageiro

        def correr() -> None:
            try:
                q = pedir(espera.contexto)
            except Exception as e:  # noqa: BLE001 - qualquer falha leva às perguntas fixas
                if isinstance(e, MotorSobrecarregado):
                    PAUSA.pausar()  # as pesquisas e as perguntas seguintes não esperam por ele
                erro = str(e) or type(e).__name__
                try:
                    mensageiro.falhou.emit(geracao, erro)
                except RuntimeError:  # a janela já fechou
                    pass
                return
            try:
                mensageiro.chegou.emit(geracao, q)
            except RuntimeError:
                pass

        # uma thread que não prende o programa ao fechar (o pedido ao motor pode demorar minutos)
        threading.Thread(target=correr, name="perguntas-do-motor", daemon=True).start()
        self._prazo.start(int(PRAZO_MOTOR_S * 1000))

    def _chegou(self, geracao: int, q: Questionario) -> None:
        if geracao != self._geracao or not isinstance(self.guiao, GuiaoMotor) or not self.a_pensar():
            return  # chegou tarde: entretanto recomeçou, voltou ou passou às perguntas fixas
        self._nova_geracao()
        self._congelar(tirar=True)
        self.guiao.receber(q)
        self._mostrar_atual()

    def _demorou(self) -> None:
        self._falhou(self._geracao, f"o motor está a demorar mais de {PRAZO_MOTOR_S:.0f} s")

    def _falhou(self, geracao: int, erro: str) -> None:
        """O motor falhou ou demorou (sem quota, sem rede, sobrecarregado, resposta estragada): seguem as perguntas
        fixas, com o que já se sabe."""
        guiao = self.guiao
        if geracao != self._geracao or not isinstance(guiao, GuiaoMotor) or not self.a_pensar():
            return
        self._nova_geracao()
        self._congelar(tirar=True)
        porque = erro.strip().rstrip('.')[:140]
        guardada = None
        if self.guardadas is not None and guiao.rondas == 0:
            try:
                guardada = self.guardadas(guiao.contexto())
            except Exception:  # noqa: BLE001 - sem as guardadas, seguem as habituais
                guardada = None
        if guardada:  # 9.7: o motor já fez as perguntas a este pedido
            q, dia = guardada
            self.nota(f"Não consegui preparar as perguntas ({porque}). Uso as que o motor fez para este pedido a {dia}.",
                      "aviso")
            guiao.receber(q)
            self._mostrar_atual()
            return
        self.nota(f"Não consegui preparar as perguntas ({porque}). Sigo com as perguntas habituais.", "aviso")
        fixo = Guiao()
        if guiao.texto:
            fixo.responder([], guiao.texto)   # o que escreveu é o que procura
        else:
            fixo.responder([guiao.tipo] if guiao.tipo else [])
        if guiao.quantidade is not None:     # escrita com o pedido: não se pergunta outra vez
            fixo.quantidade = guiao.quantidade
            fixo.respondidas.add("quantidade")
        fixo._antes.clear()                  # "Voltar" não volta a uma resposta que a pessoa não deu
        self.guiao = fixo
        self._mostrar_atual()

    def com_motor(self) -> bool:
        return self._pedir() is not None

    def perguntar_sobre(self, texto: str, quantidade: float | None = None, escrito: str = "") -> None:
        """Começa a conversa pelo que a pessoa escreveu (escrito; texto e quantidade já separados): o motor pergunta o
        que falta."""
        self._congelar(tirar=self.a_pensar())
        self._nova_geracao()
        self._juntar(_bolha(escrito or texto, "pessoa"))
        self.guiao = self._novo_guiao(texto, quantidade)
        self._mostrar_atual()

    def corrigir_antes(self, texto: str, quantidade: float | None, escrito: str,
                       sugestoes: list[tuple[str, list[str]]]) -> None:
        """Há palavras que parecem mal escritas ("Fetso"): pergunta o que são e depois segue como sem elas (as
        perguntas do motor, ou a pesquisa)."""
        self._congelar(tirar=self.a_pensar())
        self._nova_geracao()
        self._juntar(_bolha(escrito or texto, "pessoa"))
        self.guiao = GuiaoCorrecao(texto, quantidade, sugestoes, com_motor=self.com_motor())
        self._mostrar_atual()

    def _mostrar_atual(self) -> None:
        p = self.guiao.atual()
        self._atualizar_respostas()
        if isinstance(p, Corrigido):  # as palavras estão escolhidas: segue como se tivesse escrito assim
            if p.com_motor:
                self.guiao = self._novo_guiao(p.texto, p.quantidade)
            else:
                self.guiao = self._novo_guiao()
                self.pesquisar.emit([{"descricao": p.texto, "quantidade": p.quantidade}])
            self._mostrar_atual()
            return
        if isinstance(p, AEspera):
            self.ativo = _bolha("A preparar as perguntas…", cor=MUTED)
            self._juntar(self.ativo)
            self._perguntar_ao_motor(p)
            return
        caixa = QWidget()
        lay = QVBoxLayout(caixa)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.chips = {}
        self.b_continuar = self.b_pesquisar = self.b_na_web = self.ficha = None
        if isinstance(p, Resumo):
            self._mostrar_resumo(p, lay)
        else:
            bolha = _bolha(p.texto)
            caixa.rotulo = bolha.rotulo
            lay.addWidget(bolha)
            botoes = []
            for op in p.opcoes:
                b = self.chips[op] = _chip(op, p.varias)
                if p.varias:
                    b.toggled.connect(self._marcou)
                else:
                    b.clicked.connect(lambda _=False, op=op: self.responder([op]))
                botoes.append(b)
            if p.nao_sei:
                b = self.chips[NAO_SEI] = _chip(NAO_SEI)
                b.clicked.connect(lambda: self.responder([]))
                botoes.append(b)
            if p.outro:
                b = self.chips[OUTRO] = _chip(OUTRO, True)
                b.clicked.connect(lambda: self._pedir_texto(p))
                botoes.append(b)
            if botoes:
                lay.addWidget(_fluxo(botoes, nome="Opcoes"))
            fundo = []
            if p.varias:
                self.b_continuar = QPushButton("Continuar", objectName="Primary", enabled=False)
                self.b_continuar.clicked.connect(lambda: self.responder(
                    [op for op in p.opcoes if self.chips[op].isChecked()]))
                fundo.append(self.b_continuar)
            if self.guiao.pode_voltar():
                fundo.append(self._b_voltar())
            if fundo:
                lay.addWidget(_fluxo(fundo, nome="Opcoes"))
        self.ativo = caixa
        if isinstance(p, Pergunta) and self._mensagens() == 0:  # conversa vazia: só a pergunta, ao centro
            _ao_centro(caixa, True)
            self.destaque = caixa
        self._juntar(caixa)
        if isinstance(p, Pergunta) and p.aberta:
            self._pedir_texto(p)

    def _mostrar_resumo(self, r: Resumo, lay: QVBoxLayout) -> None:
        qtd = f"\nQuantidade: {r.quantidade:g}" if r.quantidade is not None else ""
        if not r.pesquisas:
            lay.addWidget(_bolha("Ficou sem nada para pesquisar. Volte atrás ou recomece.", cor=WARN))
        elif r.demais:
            lay.addWidget(_bolha(f"São {len(r.pesquisas)} pesquisas e o máximo de uma vez é {parametros.v().pesquisas_max}: volte "
                                 "atrás e escolha menos opções.", cor=WARN))
        else:
            lay.addWidget(_bolha("Vou pesquisar:\n" + "\n".join(r.pesquisas) + qtd))
            ficha = r.ficha()
            if ficha:  # 9.10: como se vai comparar cada característica, antes de carregar em Pesquisar
                self.ficha = _bolha(ficha, cor=MUTED)
                lay.addWidget(self.ficha)
        botoes = []
        if r.pesquisas and not r.demais:
            self.b_pesquisar = QPushButton("Pesquisar", objectName="Primary")
            self.b_pesquisar.clicked.connect(lambda: self._confirmar(r))
            botoes.append(self.b_pesquisar)
            if self.na_web:
                self.b_na_web = QPushButton(f"Ver no {self.na_web}", objectName="Ghost")
                self.b_na_web.setToolTip(f"Abre no navegador uma pesquisa normal no {self.na_web}, já com estas "
                                         "especificações")
                self.b_na_web.setCursor(Qt.PointingHandCursor)
                self.b_na_web.clicked.connect(lambda: self.ver_na_web.emit(list(r.pesquisas)))
                botoes.append(self.b_na_web)
        botoes.append(self._b_voltar())
        b = QPushButton("Recomeçar", objectName="Ghost")
        b.clicked.connect(self.recomecar)
        botoes.append(b)
        lay.addWidget(_fluxo(botoes, nome="Opcoes"))

    def _b_voltar(self) -> QPushButton:
        b = QPushButton("Voltar", objectName="Ghost")
        b.setIcon(icon("chevron-left", MUTED))
        b.setToolTip("Voltar à pergunta anterior (também pode clicar numa resposta para a mudar)")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(self.voltar)
        return b

    def _marcou(self, *_a) -> None:
        if self.b_continuar is not None:
            self.b_continuar.setEnabled(any(b.isChecked() for t, b in self.chips.items() if t != OUTRO))

    def _pedir_texto(self, p: Pergunta) -> None:
        self.espera_texto = True
        self.pede_texto.emit(p.dica or "Escreva a resposta")

    # ------------------------------------------------------------------ respostas
    def responder(self, valores: list[str], outro: str = "") -> None:
        if not isinstance(self.guiao.atual(), Pergunta):
            return
        self._congelar()
        bolha = _bolha(texto_da_resposta(valores, outro), "pessoa", resposta=True)
        lb = bolha.rotulo
        lb.guiao, lb.profundidade = self.guiao, len(self.guiao._antes)
        lb.clicada.connect(lambda: self.mudar_resposta(lb))
        self._respostas.append(lb)
        self._juntar(bolha)
        self.guiao.responder(valores, outro)
        self._mostrar_atual()

    def mudar_resposta(self, lb: _Resposta) -> None:
        """Clicou numa resposta já dada: volta a essa pergunta (as respostas seguintes deixam de contar)."""
        g, n = lb.guiao, lb.profundidade
        if g is not self.guiao or n >= len(g._antes):
            return  # de uma conversa que já acabou (pesquisou ou recomeçou)
        self._congelar(tirar=self.a_pensar())
        self._nova_geracao()
        del g._antes[n + 1:]
        g.voltar()  # o estado de antes desta resposta
        self._mostrar_atual()

    def _atualizar_respostas(self) -> None:
        """Só as respostas desta conversa, até à pergunta atual, se podem clicar."""
        vivas = []
        for lb in self._respostas:
            try:
                ativa = lb.guiao is self.guiao and lb.profundidade < len(self.guiao._antes)
                lb.ativar(ativa)
            except RuntimeError:  # já saiu da conversa (as mensagens mais antigas saem)
                continue
            if ativa:
                vivas.append(lb)
        self._respostas = vivas

    def escrever(self, texto: str) -> None:
        """Texto escrito na caixa quando uma pergunta o pede ("Outro" ou pergunta aberta)."""
        if texto.strip():
            self.responder([], texto)

    def voltar(self) -> None:
        if not self.guiao.pode_voltar():
            return
        self._congelar()
        self._nova_geracao()
        self.guiao.voltar()
        self._mostrar_atual()

    def recomecar(self) -> None:
        """Volta à primeira pergunta (as mensagens anteriores ficam, como num chat)."""
        self._congelar(tirar=self.a_pensar())
        self._nova_geracao()
        self.guiao = self._novo_guiao()
        self._mostrar_atual()

    def _confirmar(self, r: Resumo) -> None:
        self._congelar()
        self.guiao = self._novo_guiao()
        self.pesquisar.emit(r.itens())
        self._mostrar_atual()  # a pergunta seguinte já fica à espera; os resultados entram antes dela

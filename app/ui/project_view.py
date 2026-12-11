"""Uma "caixa" de projeto: chat, resultados, base de dados, pedidos e comparações."""
from __future__ import annotations

import html
import mimetypes
import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout,
                               QWidget)

from .. import emails, orcamento
from ..config import Config
from ..db import NAO_ENCONTRADO, Project, ProjectStore
from ..export import export
from ..llm import Engine, Image, LLMError
from ..postprocess import not_found
from ..search import ItemResult, Searcher
from ..validacao import reject, validate
from ..web import WebSearcher
from .results_table import ResultsTable
from .theme import ACCENT, ACCENT_HOVER, DANGER, MUTED, TEXT, WARN, icon
from .worker import Worker

EXPORT_FILTER = "Excel (*.xlsx);;CSV (*.csv);;PDF (*.pdf)"


def _fmt_cost(c) -> str:
    return "n/d" if c is None else f"{c:.4f} USD"


def _card() -> QFrame:
    f = QFrame(objectName="Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    return f


def _btn(text: str, ico: str | None = None, kind: str | None = None) -> QPushButton:
    b = QPushButton(f" {text}" if ico else text)
    if kind:
        b.setObjectName(kind)
    if ico:
        b.setIcon(icon(ico, "#ffffff" if kind == "Primary" else (MUTED if kind == "Ghost" else TEXT)))
    return b


class ProjectView(QWidget):
    def __init__(self, project: Project, store: ProjectStore, main, parent=None):
        super().__init__(parent)
        self.project = project
        self.store = store
        self.main = main                   # MainWindow: config, motor selecionado
        self.db = store.db(project.id)
        self.worker: Worker | None = None
        self.last_failed: ItemResult | None = None

        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        tabs.tabBar().setDrawBase(False)
        tabs.addTab(self._build_search_tab(), icon("search", MUTED), "Pesquisa")
        tabs.addTab(self._build_db_tab(), icon("folder", MUTED), "Base de dados")
        tabs.addTab(self._build_requests_tab(), icon("mail", MUTED), "Pedidos a fornecedores")
        tabs.addTab(self._build_comp_tab(), icon("eye", MUTED), "Comparações")
        tabs.currentChanged.connect(self._tab_changed)
        self.tabs = tabs
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 0)
        lay.addWidget(tabs)
        for m in self.db.chat_history()[-200:]:
            self._chat_html(m["papel"], m["texto"], save=False)
        self.update_photo_button()

    @property
    def cfg(self) -> Config:
        return self.main.cfg

    # ================================================================== Pesquisa
    def _build_search_tab(self) -> QWidget:
        w = QWidget()
        split = QSplitter(Qt.Vertical)

        # ---- cartão de pesquisa
        chat = _card()
        cl = chat.layout()
        title = QHBoxLayout()
        title.addWidget(QLabel("Pesquisar material", objectName="CardTitle"))
        title.addStretch()
        self.status = QLabel("", objectName="Hint")
        title.addWidget(self.status)
        cl.addLayout(title)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.input = QLineEdit(objectName="BigInput",
                               placeholderText='Descreva o material, ex: tubo pneumático 1/2 polegada')
        self.input.addAction(icon("search", MUTED), QLineEdit.LeadingPosition)
        self.input.returnPressed.connect(self.send)
        self.btn_send = QPushButton(" Pesquisar", objectName="Primary")
        self.btn_send.setIcon(icon("search", "#ffffff"))
        self.btn_send.setMinimumHeight(40)
        self.btn_send.clicked.connect(self.send)
        self.btn_file = QPushButton(" Importar orçamento")
        self.btn_file.setIcon(icon("file"))
        self.btn_file.setToolTip("Pesquisar todas as linhas de um ficheiro de orçamento (.txt)")
        self.btn_file.clicked.connect(self.load_budget)
        self.btn_photo = QPushButton(" Foto")
        self.btn_photo.setIcon(icon("camera"))
        self.btn_photo.clicked.connect(self.photo)
        for b in (self.btn_file, self.btn_photo):
            b.setMinimumHeight(40)
        row.addWidget(self.input, 1)
        for b in (self.btn_send, self.btn_file, self.btn_photo):
            row.addWidget(b)
        cl.addLayout(row)
        opts = QHBoxLayout()
        opts.setSpacing(20)
        self.chk_compare = QCheckBox("Comparar os dois motores lado a lado")
        self.chk_web = QCheckBox("Procurar nos sites mesmo que já exista na base local")
        opts.addWidget(self.chk_compare)
        opts.addWidget(self.chk_web)
        opts.addStretch()
        cl.addLayout(opts)
        self.chat = QTextBrowser()
        self.chat.setOpenExternalLinks(True)
        self.chat.document().setDocumentMargin(2)
        self.chat.document().setDefaultStyleSheet(f"p {{ margin: 0; }} .t {{ color: {MUTED}; }}")
        cl.addWidget(self.chat, 1)
        split.addWidget(chat)

        # ---- cartão de resultados
        res = _card()
        rl = res.layout()
        self.res_split = QSplitter(Qt.Horizontal)
        self.t_main = ResultsTable("Resultados")
        self.t_cmp = ResultsTable("")
        for t in (self.t_main, self.t_cmp):
            t.on_validate = lambda rows, t=t: self._validate(t, rows)
            t.on_reject = lambda rows, t=t: self._reject(t, rows)
            t.engine_name = self.main.engine_name
            self.res_split.addWidget(t)
        self.t_cmp.hide()
        rl.addWidget(self.res_split)
        bar = QHBoxLayout()
        b_val = QPushButton(" Guardar marcadas", objectName="Primary")
        b_val.setIcon(icon("check", "#ffffff"))
        b_val.setToolTip("Grava na base de dados as referências com a caixa marcada")
        b_val.clicked.connect(self.validate_checked)
        b_rej = QPushButton(" Rejeitar selecionadas", objectName="Danger")
        b_rej.setIcon(icon("x"))
        b_rej.setToolTip("As linhas selecionadas deixam de ser sugeridas")
        b_rej.clicked.connect(self.reject_selected)
        b_clear = QPushButton(" Limpar", objectName="Ghost")
        b_clear.setIcon(icon("reset", MUTED))
        b_clear.clicked.connect(self.clear_results)
        b_exp = QPushButton(" Exportar")
        b_exp.setIcon(icon("download"))
        b_exp.clicked.connect(lambda: self._export(self.t_main.visible_rows() + (
            self.t_cmp.visible_rows() if self.t_cmp.isVisible() else []), "resultados"))
        for b in (b_val, b_rej, b_clear):
            bar.addWidget(b)
        bar.addStretch()
        bar.addWidget(b_exp)
        rl.addLayout(bar)
        split.addWidget(res)
        split.setSizes([400, 440])

        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.addWidget(split)
        return w

    # ------------------------------------------------------------------ histórico
    def _chat_html(self, papel: str, texto: str, save: bool = True) -> None:
        if save:
            self.db.add_chat(papel, texto)
        body = html.escape(texto).replace("\n", "<br>")
        if papel == "user":
            row = (f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top:10px"><tr><td>'
                   f'<span style="color:{ACCENT}; font-weight:600">{body}</span></td></tr></table>')
        else:
            color = {"aviso": WARN, "erro": DANGER}.get(papel, TEXT)
            tag = {"aviso": "Aviso", "erro": "Erro"}.get(papel)
            pre = f'<span style="color:{color}; font-weight:600">{tag}</span>&nbsp;&nbsp;' if tag else ""
            txt_color = MUTED if tag else TEXT
            row = (f'<table cellspacing="0" cellpadding="0" style="margin-left:14px; margin-top:3px"><tr><td>'
                   f'{pre}<span style="color:{txt_color}">{body}</span></td></tr></table>')
        self.chat.append(row)

    def say(self, texto: str, papel: str = "agente") -> None:
        self._chat_html(papel, texto)

    def busy(self, on: bool) -> None:
        for b in (self.btn_send, self.btn_file, self.input):
            b.setEnabled(not on)
        self.btn_photo.setEnabled(not on and self._photo_allowed())
        if not on:
            self.status.setText("")
        self.main.set_busy(on)

    def _run(self, fn, on_done, on_item=None) -> None:
        if self.worker and self.worker.isRunning():
            return
        self.busy(True)
        self.worker = Worker(fn, self)
        self.worker.progress.connect(self.status.setText)
        if on_item:
            self.worker.item.connect(on_item)
        self.worker.done.connect(lambda res: (self.busy(False), on_done(res)))
        self.worker.failed.connect(lambda err: (self.busy(False), self.say(err, "erro")))
        self.worker.start()

    def _searcher(self, worker: Worker) -> Searcher:
        return Searcher(self.cfg, self.store, self.project.id, web=self._shared_web(),
                        progress=worker.progress.emit)

    def _shared_web(self) -> WebSearcher:
        """Um só leitor de páginas por projeto: guarda páginas, robots.txt e a estrutura de cada loja entre
        pesquisas (mais rápido). É recriado se os sites ou as opções web mudarem nas Definições."""
        chave = (tuple((s.domain, s.search_url) for s in self.cfg.sites), self.cfg.web.timeout_s,
                 self.cfg.web.respeitar_robots, self.cfg.web.paginas_por_site)
        web = getattr(self, "_web", None)
        if web is None or getattr(self, "_web_chave", None) != chave:
            if web is not None:
                web.close()
            self._web, self._web_chave = WebSearcher(self.cfg), chave
        return self._web

    def close_web(self) -> None:
        if getattr(self, "_web", None) is not None:
            self._web.close()
            self._web = None

    # ------------------------------------------------------------------ pesquisa
    def send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.say(text, "user")
        itens = orcamento.parse_text(text) if "\n" in text else [orcamento.parse_line(text)]
        self.search(itens)

    def load_budget(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Abrir orçamento", str(Path.home()), "Texto (*.txt);;Todos (*)")
        if not path:
            return
        itens = orcamento.read_file(Path(path))
        if not itens:
            QMessageBox.information(self, "Orçamento", "O ficheiro não tem linhas de material.")
            return
        self.say(f"Orçamento {Path(path).name}: {len(itens)} materiais.", "user")
        self.search(itens)

    def search(self, itens: list[dict]) -> None:
        compare = self.chk_compare.isChecked()
        force_web = self.chk_web.isChecked()
        engine = self.main.current_engine()
        engines = self.main.all_engines() if compare else None
        if compare and len(engines) < 2:
            self.say("Modo comparação precisa dos dois motores configurados (Definições).", "aviso")
            return
        if not compare and engine is None and not getattr(self, "_avisou_sem_motor", False):
            # a base local e as páginas das lojas funcionam sem chaves; avisa uma vez por sessão
            self._avisou_sem_motor = True
            self.say(f"Nenhum motor pronto ({self.main.missing_engines()}). Pesquiso na base local e nos sites, "
                     "lendo as referências tal como as lojas as escrevem, mas sem interpretar o pedido: confirme "
                     "cada resultado no link. Para resultados mais certeiros, guarde a chave do Claude ou do "
                     f"{self.main.engine_name('openai')} nas Definições.", "aviso")
        self.t_cmp.setVisible(compare)
        if compare:
            self.t_main.header.setText(engines[0].primary.nome)
            self.t_cmp.header.setText(engines[1].primary.nome)
        else:
            self.t_main.header.setText("Resultados")

        def job(wk: Worker):
            s = self._searcher(wk)
            try:
                out = []
                for i, it in enumerate(itens, 1):
                    wk.progress.emit(f"[{i}/{len(itens)}] {it['descricao']}")
                    try:
                        if compare:
                            r = s.compare_item(engines, it["descricao"], it.get("quantidade"))
                        elif engine is None:
                            r = [s.search_without_engine(it["descricao"], it.get("quantidade"), force_web)]
                        else:
                            r = [s.search_item(engine, it["descricao"], it.get("quantidade"), force_web)]
                    except Exception as e:  # um material com erro não pára o resto do orçamento
                        r = [ItemResult(pedido=it["descricao"], quantidade=it.get("quantidade"), motor=None,
                                        modelo="", erro=f"{type(e).__name__}: {str(e)[:200]}",
                                        resultados=[not_found(it["descricao"], it.get("quantidade"),
                                                              "Erro inesperado nesta pesquisa.", None)])]
                    wk.item.emit(r)
                    out.append(r)
                return out
            finally:
                if s.web is not getattr(self, "_web", None):
                    s.web.close()  # só fecha leitores que não são o partilhado

        self._run(job, self._search_done, self._show_item)

    def _show_item(self, results: list[ItemResult]) -> None:
        tables = [self.t_main, self.t_cmp] if len(results) > 1 else [self.t_main]
        for t, r in zip(tables, results):
            t.add_results(r.resultados)
        parts = []
        for r in results:
            linha = self._summary(r)
            if len(results) > 1:
                linha = f"[{self.main.engine_name(r.motor)} · {r.tempo_llm_s:.1f} s · {_fmt_cost(r.custo_usd)}] " + linha
            parts.append(linha)
            for a in r.avisos:
                self.say(a, "aviso")
        self.say("\n".join(parts))
        if len(results) > 1:
            for t, r in zip(tables, results):
                t.header.setText(f"{self.main.engine_name(r.motor)}  ·  resposta {r.tempo_llm_s:.1f} s"
                                 f" (total {r.tempo_total_s:.1f} s)  ·  custo {_fmt_cost(r.custo_usd)}")
                t.header.setToolTip(f"Modelo: {r.modelo or 'n/d'}")
        if not any(r.encontrado for r in results):
            self.last_failed = results[0]
        self.update_photo_button()

    def _summary(self, r: ItemResult) -> str:
        if r.erro:
            return f"{r.pedido}: erro ({r.erro})"
        main = [x for x in r.resultados if x["referencia"] != NAO_ENCONTRADO]
        if not main:
            d = r.resultados[0].get("duvida") if r.resultados else None
            return f"{r.pedido}: não encontrado." + (f" {d}" if d else "")
        top = main[0]
        txt = f"{r.pedido} → {top['referencia']}" + (f" ({top['marca']})" if top.get("marca") else "") + \
              f", {top['confianca']}"
        if top.get("origem") == "local":
            txt += ", da base local"
        alts = [x["referencia"] for x in main[1:]]
        if alts:
            txt += f". Alternativas: {', '.join(alts)}"
        if top.get("duvida") and top["confianca"] != "exato":
            txt += f". {top['duvida']}"
        return txt

    def _search_done(self, out) -> None:
        n = sum(len(x) for x in out)
        custo = [r.custo_usd for x in out for r in x if r.custo_usd is not None]
        if len(out) > 1:
            self.say(f"Concluído: {len(out)} materiais." + (f" Custo total estimado: {sum(custo):.4f} USD." if custo else ""))
        self._refresh_comp()
        _ = n

    # ------------------------------------------------------------------ foto (último recurso)
    def _photo_allowed(self) -> bool:
        eng = self.main.current_engine()
        return bool(self.last_failed) and eng is not None and eng.supports_vision()

    def update_photo_button(self) -> None:
        eng = self.main.current_engine()
        allowed = self._photo_allowed()
        self.btn_photo.setEnabled(allowed and not (self.worker and self.worker.isRunning()))
        if eng is None:
            self.btn_photo.setToolTip("A pesquisa por foto precisa de um motor com chave (Definições).")
        elif not eng.supports_vision():
            self.btn_photo.setToolTip("O motor selecionado não suporta imagens. Escolha um modelo com visão nas Definições.")
        elif not self.last_failed:
            self.btn_photo.setToolTip("Disponível só quando a pesquisa por descrição não encontra o material.")
        else:
            self.btn_photo.setToolTip(f"Enviar foto de: {self.last_failed.pedido}")

    def photo(self) -> None:
        if not self._photo_allowed():
            self.update_photo_button()
            return
        path, _ = QFileDialog.getOpenFileName(self, "Foto do material", str(Path.home()),
                                              "Imagens (*.jpg *.jpeg *.png *.webp *.gif)")
        if not path:
            return
        data = Path(path).read_bytes()
        if len(data) > 5 * 1024 * 1024:
            QMessageBox.warning(self, "Foto", "A imagem tem mais de 5 MB. Reduza o tamanho e tente de novo.")
            return
        img = Image(data, mimetypes.guess_type(path)[0] or "image/jpeg")
        failed = self.last_failed
        engine = self.main.current_engine()
        self.say(f"Foto enviada para: {failed.pedido}", "user")

        def job(wk: Worker):
            s = self._searcher(wk)
            try:
                return s.search_photo(engine, img, failed.pedido, failed.quantidade)
            finally:
                if s.web is not getattr(self, "_web", None):
                    s.web.close()

        def done(res):
            desc, r = res
            codigos = ", ".join(desc.get("codigos") or []) or "nenhum legível"
            self.say(f"Na foto: {desc.get('tipo')}; marca: {desc.get('marca') or 'n/d'}; códigos: {codigos}. "
                     f"A pesquisar: {r.pedido}")
            self.last_failed = None
            self._show_item([r])

        self._run(job, done)

    # ------------------------------------------------------------------ validação
    def _validate(self, table: ResultsTable, rows: list[dict]) -> None:
        n = 0
        for r in rows:
            try:
                validate(self.db, r)
                table.mark(r, "validado")
                n += 1
            except ValueError as e:
                self.say(str(e), "aviso")
        if n:
            self.status.setText(f"{n} referência(s) gravada(s) na base de dados.")
            self.refresh_db()

    def _reject(self, table: ResultsTable, rows: list[dict]) -> None:
        for r in rows:
            reject(self.db, r)
            table.mark(r, "rejeitado")
        if rows:
            self.status.setText(f"{len(rows)} referência(s) rejeitada(s).")

    def validate_checked(self) -> None:
        any_ = False
        for t in (self.t_main, self.t_cmp):
            rows = t.checked()
            if rows:
                any_ = True
                self._validate(t, rows)
        if not any_:
            QMessageBox.information(self, "Validar", "Marque a checkbox das referências a gravar.")

    def reject_selected(self) -> None:
        for t in (self.t_main, self.t_cmp):
            rows = [r for r in t.selected() if not r.get("_estado") and r["referencia"] != NAO_ENCONTRADO]
            self._reject(t, rows)

    def clear_results(self) -> None:
        self.t_main.clear()
        self.t_cmp.clear()

    def _export(self, rows: list[dict], nome: str) -> None:
        if not rows:
            QMessageBox.information(self, "Exportar", "Não há linhas para exportar.")
            return
        default = str(Path.home() / f"{self.project.nome} - {nome}.xlsx")
        path, flt = QFileDialog.getSaveFileName(self, "Exportar", default, EXPORT_FILTER)
        if not path:
            return
        ext = {"Excel": ".xlsx", "CSV": ".csv", "PDF": ".pdf"}[flt.split(" ")[0]]
        if Path(path).suffix.lower() not in (".xlsx", ".csv", ".pdf"):
            path += ext
        try:
            export(rows, Path(path), f"{self.project.nome} · {nome}")
            self.status.setText(f"Exportado: {path}")
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Exportar", f"Não foi possível exportar: {e}")

    # ================================================================== Base de dados
    def _build_db_tab(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(12, 12, 12, 12)
        card = _card()
        outer.addWidget(card)
        lay = card.layout()
        lay.addWidget(QLabel("Referências guardadas", objectName="CardTitle"))
        top = QHBoxLayout()
        self.db_filter = QLineEdit(placeholderText="Procurar nas referências guardadas…")
        self.db_filter.addAction(icon("search", MUTED), QLineEdit.LeadingPosition)
        self.db_filter.textChanged.connect(self.refresh_db)
        top.addWidget(self.db_filter)
        b_del = _btn("Apagar selecionadas", "trash", "Danger")
        b_del.clicked.connect(self._delete_refs)
        b_exp = _btn("Exportar", "download")
        b_exp.clicked.connect(lambda: self._export(self._db_rows, "referências validadas"))
        top.addWidget(b_del)
        top.addWidget(b_exp)
        lay.addLayout(top)
        self.db_cols = [("Referência", "referencia"), ("Marca", "marca"), ("Fornecedor", "fornecedor"),
                        ("Descrição", "descricao"), ("Preço", "preco"), ("Data", "data"), ("Datasheet", "datasheet"),
                        ("Página", "link"), ("Qtd.", "quantidade"), ("Material pedido", "pedido_original"),
                        ("Motor", "motor")]
        self.db_table = QTableWidget(0, len(self.db_cols))
        self.db_table.setHorizontalHeaderLabels([c[0] for c in self.db_cols])
        self.db_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.db_table.verticalHeader().setVisible(False)
        self.db_table.verticalHeader().setDefaultSectionSize(36)
        self.db_table.setAlternatingRowColors(True)
        self.db_table.setShowGrid(False)
        self.db_table.setWordWrap(False)
        hh = self.db_table.horizontalHeader()
        hh.setStretchLastSection(True)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for i, wd in enumerate([150, 100, 140, 260, 120, 100, 95, 95, 60, 200, 90]):
            self.db_table.setColumnWidth(i, wd)
        self.db_table.cellDoubleClicked.connect(self._db_open)
        self.db_table.itemChanged.connect(self._db_item_changed)
        lay.addWidget(self.db_table)
        lay.addWidget(QLabel("Dica: pode editar a quantidade e o preço diretamente na tabela.", objectName="Hint"))
        self._db_rows: list[dict] = []
        self.refresh_db()
        return w

    def refresh_db(self) -> None:
        q = self.db_filter.text().strip() if hasattr(self, "db_filter") else ""
        self._db_rows = self.db.search_local(q, limit=500) if q else self.db.references()
        t = self.db_table
        t.blockSignals(True)
        t.setRowCount(0)
        for r in self._db_rows:
            i = t.rowCount()
            t.insertRow(i)
            for c, (_, k) in enumerate(self.db_cols):
                v = r.get(k)
                if k == "quantidade" and v is not None:
                    v = f"{v:g}"
                elif k in ("link", "datasheet") and v:
                    v = "Abrir"
                elif k == "motor" and v:
                    v = self.main.engine_name(v)
                it = QTableWidgetItem("" if v is None else str(v))
                if k in ("link", "datasheet") and r.get(k):
                    it.setIcon(icon("link", ACCENT_HOVER))
                    it.setForeground(QColor(ACCENT_HOVER))
                    it.setToolTip(f"{r[k]}\n(duplo clique para abrir)")
                elif k in ("descricao", "pedido_original", "fornecedor") and v:
                    it.setToolTip(str(v))
                if k == "referencia":
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                if k not in ("quantidade", "preco"):
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(i, c, it)
        t.blockSignals(False)

    def _db_open(self, row: int, col: int) -> None:
        key = self.db_cols[col][1]
        url = self._db_rows[row].get(key) if key in ("link", "datasheet") else None
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _db_item_changed(self, item: QTableWidgetItem) -> None:
        r = self._db_rows[item.row()]
        key = self.db_cols[item.column()][1]
        val = item.text().strip()
        if key == "quantidade":
            try:
                val = float(val.replace(",", ".")) if val else None
            except ValueError:
                self.refresh_db()
                return
        self.db.update_reference(r["id"], **{key: val or None})
        r[key] = val

    def _delete_refs(self) -> None:
        rows = sorted({i.row() for i in self.db_table.selectedIndexes()})
        if not rows:
            return
        if QMessageBox.question(self, "Apagar", f"Apagar {len(rows)} referência(s) validada(s)?") != QMessageBox.Yes:
            return
        for i in rows:
            self.db.delete_reference(self._db_rows[i]["id"])
        self.refresh_db()

    # ================================================================== Pedidos
    def _build_requests_tab(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(12, 12, 12, 12)
        card = _card()
        outer.addWidget(card)
        lay = card.layout()
        lay.addWidget(QLabel("Pedidos de preço a fornecedores", objectName="CardTitle"))
        top = QHBoxLayout()
        self.signature = QLineEdit(placeholderText="Assinatura (nome / empresa)")
        b_gen = _btn("Gerar rascunhos", "mail", "Primary")
        b_gen.setToolTip("Cria um rascunho por fornecedor com as referências guardadas que ainda não têm preço")
        b_gen.clicked.connect(self.generate_drafts)
        top.addWidget(self.signature, 1)
        top.addWidget(b_gen)
        lay.addLayout(top)
        split = QSplitter(Qt.Horizontal)
        self.req_list = QListWidget()
        self.req_list.currentItemChanged.connect(self._show_request)
        self.req_text = QPlainTextEdit()
        self.req_text.setReadOnly(True)
        split.addWidget(self.req_list)
        split.addWidget(self.req_text)
        split.setSizes([240, 600])
        lay.addWidget(split)
        bot = QHBoxLayout()
        b_copy = _btn("Copiar texto", "copy")
        b_copy.clicked.connect(lambda: (QGuiApplication.clipboard().setText(self.req_text.toPlainText()),
                                        self.main.statusBar().showMessage("Rascunho copiado.", 4000)))
        b_del = _btn("Apagar rascunho", "trash", "Danger")
        b_del.clicked.connect(self._delete_request)
        bot.addWidget(QLabel("São só rascunhos: a aplicação nunca envia emails.", objectName="Hint"))
        bot.addStretch()
        bot.addWidget(b_del)
        bot.addWidget(b_copy)
        lay.addLayout(bot)
        self.refresh_requests()
        return w

    def generate_drafts(self) -> None:
        drafts = emails.build_drafts(self.db.references(), self.project.nome, self.signature.text().strip())
        if not drafts:
            QMessageBox.information(self, "Pedidos", "Não há referências validadas sem preço.")
            return
        for forn, corpo in drafts.items():
            self.db.save_request(forn, corpo)
        self.refresh_requests()

    def refresh_requests(self) -> None:
        self.req_list.clear()
        for r in self.db.requests():
            it = QListWidgetItem(f"{r['fornecedor']}  ({r['data']})")
            it.setData(Qt.UserRole, r)
            self.req_list.addItem(it)
        if self.req_list.count():
            self.req_list.setCurrentRow(0)
        else:
            self.req_text.clear()

    def _show_request(self, cur, _prev) -> None:
        self.req_text.setPlainText(cur.data(Qt.UserRole)["corpo"] if cur else "")

    def _delete_request(self) -> None:
        cur = self.req_list.currentItem()
        if cur:
            self.db.delete_request(cur.data(Qt.UserRole)["id"])
            self.refresh_requests()

    # ================================================================== Comparações
    def _build_comp_tab(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(12)
        c1 = _card()
        l1 = c1.layout()
        l1.addWidget(QLabel("Desempenho por motor", objectName="CardTitle"))
        l1.addWidget(QLabel("Taxa de acerto = validadas / (validadas + rejeitadas)", objectName="Hint"))
        self.stats_table = QTableWidget(0, 8)
        self.stats_table.setHorizontalHeaderLabels(["Motor", "Comparações", "Tempo médio (s)", "Custo total (USD)",
                                                    "Erros", "Validadas", "Rejeitadas", "Taxa de acerto"])
        self.stats_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.stats_table.setMaximumHeight(130)
        l1.addWidget(self.stats_table)
        outer.addWidget(c1)
        c2 = _card()
        l2 = c2.layout()
        l2.addWidget(QLabel("Registo de comparações", objectName="CardTitle"))
        self.comp_table = QTableWidget(0, 8)
        self.comp_table.setHorizontalHeaderLabels(["Data", "Material", "Motor", "Modelo", "Tempo (s)", "Custo (USD)",
                                                   "Resultados", "Validadas / rejeitadas"])
        self.comp_table.horizontalHeader().setStretchLastSection(True)
        l2.addWidget(self.comp_table)
        outer.addWidget(c2, 1)
        for t in (self.stats_table, self.comp_table):
            t.verticalHeader().setVisible(False)
            t.verticalHeader().setDefaultSectionSize(34)
            t.setShowGrid(False)
            t.setAlternatingRowColors(True)
            t.setEditTriggers(QAbstractItemView.NoEditTriggers)
            t.setSelectionBehavior(QAbstractItemView.SelectRows)
            t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._refresh_comp()
        return w

    def _refresh_comp(self) -> None:
        st = self.db.engine_stats()
        self.stats_table.setRowCount(len(st))
        for i, s in enumerate(st):
            vals = [self.main.engine_name(s["motor"]), s.get("comparacoes", 0),
                    f"{s['tempo_medio_s']:.1f}" if s.get("tempo_medio_s") is not None else "n/d",
                    f"{s.get('custo_total_usd') or 0:.4f}", s.get("erros", 0),
                    s.get("validados_total", 0), s.get("rejeitados_total", 0),
                    f"{s['taxa_acerto']:.0%}" if s.get("taxa_acerto") is not None else "n/d"]
            for c, v in enumerate(vals):
                self.stats_table.setItem(i, c, QTableWidgetItem(str(v)))
        comps = self.db.comparisons()
        self.comp_table.setRowCount(len(comps))
        for i, c in enumerate(comps):
            vals = [time.strftime("%Y-%m-%d %H:%M", time.localtime(c["ts"])), c["pedido"],
                    self.main.engine_name(c["motor"]), c["modelo"] or "", f"{c['tempo_s'] or 0:.1f}",
                    _fmt_cost(c["custo_usd"]).replace(" USD", ""),
                    c["erro"] or str(c["n_resultados"]), f"{c['validados']} / {c['rejeitados']}"]
            for j, v in enumerate(vals):
                self.comp_table.setItem(i, j, QTableWidgetItem(str(v)))

    def _tab_changed(self, idx: int) -> None:
        if idx == 1:
            self.refresh_db()
        elif idx == 2:
            self.refresh_requests()
        elif idx == 3:
            self._refresh_comp()

    def refresh_all(self) -> None:
        self.refresh_db()
        self.refresh_requests()
        self._refresh_comp()

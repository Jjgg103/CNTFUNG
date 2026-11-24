"""Lectura de expresiones de circuitos.

Notación (similar a la de Boukamp / *impedance.py*):

==========================  ============================================
Expresión                   Significado
==========================  ============================================
``R1``                      un elemento (letra + identificador)
``A-B-C``                   A, B y C en **serie**
``p(A,B,C)``                A, B y C en **paralelo**
``Rs-p(Cinf,Rp,Q1)``        Rs en serie con (Cinf ‖ Rp ‖ Q1)
==========================  ============================================

Prefijos de elemento: ``R`` resistencia, ``C`` capacitor, ``L`` inductor,
``Q`` CPE (parámetros ``Q`` y ``n``), ``W`` Warburg. La ``p`` minúscula está
reservada para el paralelo. Los nombres deben ser únicos.

Gramática::

    serie    := término ('-' término)*
    término  := 'p' '(' serie (',' serie)+ ')' | NOMBRE
    NOMBRE   := [RCLQW][A-Za-z0-9_]*
"""
from __future__ import annotations

import re

from .elements import CircuitNode, Element, Parallel, Series

_TOKEN = re.compile(r"\s*(?:(p\()|([A-Z][A-Za-z0-9_]*)|(.))")


class CircuitSyntaxError(ValueError):
    """Error de sintaxis en la expresión del circuito."""


class CircuitParser:
    """Analizador descendente recursivo de expresiones de circuito."""

    def __init__(self, text: str):
        self.text = text
        self.tokens = self._tokenize(text)
        self.pos = 0
        self.names: set[str] = set()

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        out = []
        for m in _TOKEN.finditer(text.strip()):
            tok = m.group(1) or m.group(2) or m.group(3)
            if tok and not tok.isspace():
                out.append(tok)
        return out

    # -- API ---------------------------------------------------------------
    @classmethod
    def parse(cls, text: str) -> CircuitNode:
        parser = cls(text)
        if not parser.tokens:
            raise CircuitSyntaxError("La expresión del circuito está vacía")
        node = parser._series()
        if parser.pos != len(parser.tokens):
            raise CircuitSyntaxError(f"Sobra texto a partir de '{parser.tokens[parser.pos]}'")
        return node

    # -- reglas ------------------------------------------------------------
    def _peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _take(self, expected: str | None = None) -> str:
        tok = self._peek()
        if tok is None:
            raise CircuitSyntaxError("La expresión termina de forma inesperada")
        if expected is not None and tok != expected:
            raise CircuitSyntaxError(f"Se esperaba '{expected}' y se encontró '{tok}'")
        self.pos += 1
        return tok

    def _series(self) -> CircuitNode:
        items = [self._term()]
        while self._peek() == "-":
            self._take("-")
            items.append(self._term())
        return items[0] if len(items) == 1 else Series(items)

    def _term(self) -> CircuitNode:
        tok = self._peek()
        if tok == "p(":
            self._take()
            branches = [self._series()]
            while self._peek() == ",":
                self._take(",")
                branches.append(self._series())
            self._take(")")
            if len(branches) < 2:
                raise CircuitSyntaxError("Un paralelo p(...) necesita al menos dos ramas")
            return Parallel(branches)
        return self._element()

    def _element(self) -> Element:
        tok = self._take()
        if not re.fullmatch(r"[A-Z][A-Za-z0-9_]*", tok):
            raise CircuitSyntaxError(f"Símbolo inesperado '{tok}'")
        cls = Element.registry.get(tok[0])
        if cls is None:
            raise CircuitSyntaxError(
                f"Elemento '{tok}': prefijo desconocido (use {', '.join(Element.registry)})")
        if tok in self.names:
            raise CircuitSyntaxError(f"El nombre '{tok}' está repetido")
        self.names.add(tok)
        return cls(tok)

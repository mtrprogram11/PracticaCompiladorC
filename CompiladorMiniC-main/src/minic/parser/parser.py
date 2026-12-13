"""Analizador sintáctico descendente recursivo de Mini C.

Se implementa en el **proyecto 2**. Hay un método por no terminal de la
gramática (SRS §14) y utilidades para recorrer los tokens.
"""

from minic.diagnostics import diagnostic_code
from minic.diagnostics.diagnostic_bag import DiagnosticBag
from minic.lexer.token import Token
from minic.lexer.token_type import TokenType
from minic.parser.parser_result import ParserResult
from minic.syntax_tree.expressions import (
    BinaryExpression,
    ComparisonExpression,
    Expression,
    IdentifierExpression,
    IntegerLiteral,
)
from minic.syntax_tree.program import Program
from minic.syntax_tree.statements import (
    Assignment,
    Statement,
    VariableDeclaration,
    WhileStatement,
)


class _SyntaxAbort(Exception):
    """Interna: corta la instrucción actual tras registrar el diagnóstico."""


class Parser:
    """Convierte la lista de tokens en un AST.

    Uso: ``program, diagnostics = Parser(tokens).parse()``.
    """

    def __init__(self, tokens: list[Token]) -> None:
        """Recibe los tokens del lexer, terminados en ``EOF``."""
        self._tokens = tokens
        self._current = 0
        self._diagnostics = DiagnosticBag()

    def parse(self) -> ParserResult:
        """Analiza el programa completo y devuelve el AST y los diagnósticos."""
        program = self.parse_program()
        return ParserResult(program, self._diagnostics.to_list())

    # --- No terminales (SRS §14) -------------------------------------------

    def parse_program(self) -> Program:
        """``programa → instruccion* EOF``."""
        statements: list[Statement] = []
        while not self.check(TokenType.EOF):
            statement = self.parse_statement()
            if statement is not None:
                statements.append(statement)
        return Program(tuple(statements), line=1, column=1)

    def parse_statement(self) -> Statement | None:
        """``instruccion → declaracion | asignacion | cicloWhile``.

        Devuelve ``None`` si no pudo reconocer una instrucción y tuvo que
        recuperarse.
        """
        start = self._current
        try:
            if self.check(TokenType.KW_INT):
                return self.parse_declaration()
            if self.check(TokenType.IDENTIFIER):
                return self.parse_assignment()
            if self.check(TokenType.KW_WHILE):
                return self.parse_while()
            self._fail(
                diagnostic_code.SYN001, diagnostic_code.expected_semicolon()
            )
        except _SyntaxAbort:
            self._synchronize(start)
        return None

    def parse_declaration(self) -> VariableDeclaration:
        """``declaracion → KW_INT IDENTIFIER ";" | KW_INT IDENTIFIER "=" expresion ";"``."""
        keyword = self.advance()
        name = self._expect_identifier()
        initializer = None
        if self.check(TokenType.ASSIGN):
            self.advance()
            initializer = self.parse_expression()
        self._expect_semicolon()
        return VariableDeclaration(
            name.lexeme, initializer, line=keyword.line, column=keyword.column
        )

    def parse_assignment(self) -> Assignment:
        """``asignacion → IDENTIFIER "=" expresion ";"``."""
        name = self.advance()
        if not self.check(TokenType.ASSIGN):
            self._fail(diagnostic_code.SYN001, diagnostic_code.expected_semicolon())
        self.advance()
        value = self.parse_expression()
        self._expect_semicolon()
        return Assignment(name.lexeme, value, line=name.line, column=name.column)

    def parse_while(self) -> WhileStatement:
        """``cicloWhile → KW_WHILE "(" condicion ")" bloque``."""
        keyword = self.advance()
        if not self.check(TokenType.LPAREN):
            self._fail(diagnostic_code.SYN002, diagnostic_code.expected_right_paren())
        self.advance()
        condition = self.parse_condition()
        self.expect(
            TokenType.RPAREN,
            diagnostic_code.SYN002,
            diagnostic_code.expected_right_paren(),
        )
        body = self.parse_block()
        return WhileStatement(
            condition, body, line=keyword.line, column=keyword.column
        )

    def parse_block(self) -> tuple[Statement, ...]:
        """``bloque → "{" instruccion* "}"``."""
        if not self.check(TokenType.LBRACE):
            self._fail(diagnostic_code.SYN003, diagnostic_code.expected_right_brace())
        self.advance()
        statements: list[Statement] = []
        while not self.check(TokenType.RBRACE) and not self.check(TokenType.EOF):
            statement = self.parse_statement()
            if statement is not None:
                statements.append(statement)
        self.expect(
            TokenType.RBRACE,
            diagnostic_code.SYN003,
            diagnostic_code.expected_right_brace(),
        )
        return tuple(statements)

    def parse_condition(self) -> Expression:
        """``condicion → expresion ("==" | "!=") expresion``."""
        left = self.parse_expression()
        if not (self.check(TokenType.EQUAL_EQUAL) or self.check(TokenType.NOT_EQUAL)):
            self._fail(diagnostic_code.SYN002, diagnostic_code.expected_right_paren())
        operator = self.advance()
        right = self.parse_expression()
        return ComparisonExpression(
            left, operator.lexeme, right, line=left.line, column=left.column
        )

    def parse_expression(self) -> Expression:
        """``expresion → termino (("+" | "-") termino)*`` (asocia a la izquierda)."""
        left = self.parse_term()
        while self.check(TokenType.PLUS) or self.check(TokenType.MINUS):
            operator = self.advance()
            right = self.parse_term()
            left = BinaryExpression(
                left, operator.lexeme, right, line=left.line, column=left.column
            )
        return left

    def parse_term(self) -> Expression:
        """``termino → INTEGER_LITERAL | IDENTIFIER | "(" expresion ")"``."""
        token = self.peek()
        if token.type == TokenType.INTEGER_LITERAL:
            self.advance()
            return IntegerLiteral(
                token.literal if token.literal is not None else int(token.lexeme),
                line=token.line,
                column=token.column,
            )
        if token.type == TokenType.IDENTIFIER:
            self.advance()
            return IdentifierExpression(
                token.lexeme, line=token.line, column=token.column
            )
        if token.type == TokenType.LPAREN:
            self.advance()
            inner = self.parse_expression()
            self.expect(
                TokenType.RPAREN,
                diagnostic_code.SYN002,
                diagnostic_code.expected_right_paren(),
            )
            return inner
        self._fail(diagnostic_code.SYN001, diagnostic_code.expected_semicolon())

    # --- Utilidades --------------------------------------------------------

    def peek(self) -> Token:
        """Devuelve el token actual sin consumirlo."""
        return self._tokens[self._current]

    def advance(self) -> Token:
        """Consume y devuelve el token actual; nunca avanza más allá de ``EOF``."""
        token = self._tokens[self._current]
        if token.type != TokenType.EOF:
            self._current += 1
        return token

    def check(self, token_type: str) -> bool:
        """Indica si el token actual es de tipo ``token_type``, sin consumirlo."""
        return self.peek().type == token_type

    def expect(self, token_type: str, code: str, message: str) -> Token | None:
        """Consume el token si es de tipo ``token_type``.

        Si no lo es, registra el diagnóstico ``code`` con ``message`` en la
        posición del token actual y devuelve ``None`` sin detener el análisis.
        """
        if self.check(token_type):
            return self.advance()
        token = self.peek()
        self._diagnostics.report(code, message, token.line, token.column)
        return None

    # --- Internos ----------------------------------------------------------

    def _expect_semicolon(self) -> None:
        self.expect(
            TokenType.SEMICOLON,
            diagnostic_code.SYN001,
            diagnostic_code.expected_semicolon(),
        )

    def _expect_identifier(self) -> Token:
        if not self.check(TokenType.IDENTIFIER):
            self._fail(diagnostic_code.SYN001, diagnostic_code.expected_semicolon())
        return self.advance()

    def _fail(self, code: str, message: str) -> None:
        """Registra un diagnóstico en el token actual y corta la instrucción."""
        token = self.peek()
        self._diagnostics.report(code, message, token.line, token.column)
        raise _SyntaxAbort

    def _synchronize(self, start: int) -> None:
        """Recuperación: salta hasta después de ``;`` o hasta ``}``/``EOF``.

        Garantiza avanzar al menos un token para no ciclar.
        """
        if self._current == start:
            self.advance()
        while not self.check(TokenType.EOF) and not self.check(TokenType.RBRACE):
            if self.advance().type == TokenType.SEMICOLON:
                return

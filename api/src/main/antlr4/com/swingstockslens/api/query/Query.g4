grammar Query;

// Screener-style query text, per the HLD's "query language" section:
// conditions joined by AND/OR with brackets for grouping, comparisons
// (>, <, >=, <=, =), and a right side that's a number, another field,
// or a field times a number.

query: expr EOF;

expr
    : LPAREN expr RPAREN      # parenExpr
    | condition                # conditionExpr
    | left=expr AND right=expr # andExpr   // binds tighter than OR
    | left=expr OR right=expr  # orExpr
    ;

condition: field op rhs;

rhs
    : number STAR field # rhsNumberTimesField
    | field STAR number # rhsFieldTimesNumber
    | field              # rhsField
    | number             # rhsNumber
    ;

// A field name is one or more words (e.g. "Return over 1week"); the
// parser doesn't know the valid names up front, so it just greedily
// consumes them -- FieldCatalog validates the result afterwards. Must
// start with a WORD (not a NUMBER) so a bare number like "500" on its
// own can only ever be a `number`, never mistaken for a one-word field --
// but a field can still contain a later stray number, e.g. a typo like
// "Sales growth 3 Yrs" (a space where "3Years" should have none), so that
// reports as an unknown field rather than a raw syntax error.
field: WORD (WORD | NUMBER)*;

number: NUMBER;

op: GE | LE | GT | LT | EQ;

AND: [Aa][Nn][Dd];
OR: [Oo][Rr];
GE: '>=';
LE: '<=';
GT: '>';
LT: '<';
EQ: '=';
LPAREN: '(';
RPAREN: ')';
STAR: '*';
NUMBER: [0-9]+ ('.' [0-9]+)? '%'?;
WORD: [A-Za-z0-9]+;
WS: [ \t\r\n]+ -> skip;

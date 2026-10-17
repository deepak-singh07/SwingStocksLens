package com.swingstockslens.api.query;

import java.util.List;
import java.util.stream.Collectors;

/**
 * Walks a parsed query and builds a SQL WHERE-clause fragment (with "?"
 * placeholders, never string-interpolated values) against daily_metrics.
 * Unknown field names surface as UnknownFieldException as soon as they're
 * visited, per the HLD: "stops with a clear message instead of guessing."
 */
class QuerySqlBuilder extends QueryBaseVisitor<SqlFragment> {

    @Override
    public SqlFragment visitParenExpr(QueryParser.ParenExprContext ctx) {
        SqlFragment inner = visit(ctx.expr());
        return new SqlFragment("(" + inner.sql() + ")", inner.params());
    }

    @Override
    public SqlFragment visitAndExpr(QueryParser.AndExprContext ctx) {
        return SqlFragment.combine(" AND ", visit(ctx.left), visit(ctx.right));
    }

    @Override
    public SqlFragment visitOrExpr(QueryParser.OrExprContext ctx) {
        return SqlFragment.combine(" OR ", visit(ctx.left), visit(ctx.right));
    }

    @Override
    public SqlFragment visitConditionExpr(QueryParser.ConditionExprContext ctx) {
        return visit(ctx.condition());
    }

    @Override
    public SqlFragment visitCondition(QueryParser.ConditionContext ctx) {
        String column = resolveColumn(ctx.field());
        String opSql = opSql(ctx.op());
        SqlFragment rhs = visit(ctx.rhs());
        return new SqlFragment(column + " " + opSql + " " + rhs.sql(), rhs.params());
    }

    @Override
    public SqlFragment visitRhsNumber(QueryParser.RhsNumberContext ctx) {
        return SqlFragment.of("?", parseNumber(ctx.number()));
    }

    @Override
    public SqlFragment visitRhsField(QueryParser.RhsFieldContext ctx) {
        return new SqlFragment(resolveColumn(ctx.field()), List.of());
    }

    @Override
    public SqlFragment visitRhsNumberTimesField(QueryParser.RhsNumberTimesFieldContext ctx) {
        return SqlFragment.of("? * " + resolveColumn(ctx.field()), parseNumber(ctx.number()));
    }

    @Override
    public SqlFragment visitRhsFieldTimesNumber(QueryParser.RhsFieldTimesNumberContext ctx) {
        return SqlFragment.of(resolveColumn(ctx.field()) + " * ?", parseNumber(ctx.number()));
    }

    private String resolveColumn(QueryParser.FieldContext field) {
        // field can now mix WORD and NUMBER tokens (see the grammar comment),
        // so collect all of them, in order, rather than just WORD().
        String rawName = field.children.stream().map(org.antlr.v4.runtime.tree.ParseTree::getText)
                .collect(Collectors.joining(" "));
        return FieldCatalog.columnFor(rawName);
    }

    private String opSql(QueryParser.OpContext op) {
        if (op.GE() != null) return ">=";
        if (op.LE() != null) return "<=";
        if (op.GT() != null) return ">";
        if (op.LT() != null) return "<";
        return "=";
    }

    /** "20%" and "20" are the same value -- the '%' is just a visual
     * affordance since percentage columns already store percentage points. */
    private double parseNumber(QueryParser.NumberContext number) {
        String text = number.NUMBER().getText();
        if (text.endsWith("%")) {
            text = text.substring(0, text.length() - 1);
        }
        return Double.parseDouble(text);
    }
}

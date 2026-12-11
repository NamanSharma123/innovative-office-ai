"""Exact formula builder API (no model). Typed values only; nothing is read from or written to a file."""

from decimal import Decimal, InvalidOperation
from typing import Any

from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from core.errors import error_response, reason_response
from engine import formulas
from engine.pdf_views import validated


def _shown(value: Decimal) -> str:
    """At most ten decimals (a share of a total is not shown with 28 digits); a huge value is shown as it is."""
    try:
        return format(value.quantize(Decimal("0.0000000001")).normalize(), "f")
    except InvalidOperation:
        return format(value.normalize(), "f")


class ConditionSerializer(serializers.Serializer[Any]):
    column = serializers.RegexField(r"^[A-Za-z]{1,3}$")
    operator = serializers.ChoiceField(choices=list(formulas.OPERATORS))
    value = serializers.CharField(max_length=formulas.MAX_TEXT, trim_whitespace=False)


class FormulaRequestSerializer(serializers.Serializer[Any]):
    function = serializers.ChoiceField(choices=list(formulas.FUNCTIONS))
    column = serializers.RegexField(r"^[A-Za-z]{1,3}$")
    first_row = serializers.IntegerField(min_value=1, max_value=formulas.MAX_ROW)
    last_row = serializers.IntegerField(min_value=1, max_value=formulas.MAX_ROW)
    conditions = ConditionSerializer(many=True, required=False)
    sample = serializers.CharField(max_length=200_000, required=False, trim_whitespace=False, allow_blank=True)
    separator = serializers.ChoiceField(choices=list(formulas.SEPARATORS), required=False)


class FormulaResultSerializer(serializers.Serializer[Any]):
    formula = serializers.CharField()
    explanation = serializers.CharField()
    result = serializers.CharField(allow_null=True)
    sample_rows = serializers.IntegerField()


class FormulaBuildView(GenericAPIView[Any]):
    """Builds one formula from the parts given, and works out its result on pasted sample rows if any."""

    serializer_class = FormulaResultSerializer

    def post(self, request: Request) -> Any:
        data = validated(FormulaRequestSerializer, request)
        if data is None:
            return error_response(request._request, 400)
        spec = formulas.Spec(
            data["function"], data["column"].upper(), data["first_row"], data["last_row"],
            tuple(
                formulas.Condition(c["column"].upper(), c["operator"], c["value"]) for c in data.get("conditions", [])
            ),
            data.get("separator", ","),
        )
        try:
            formula, explanation = formulas.build(spec), formulas.explain(spec)
            result: str | None = None
            rows = 0
            if data.get("sample", "").strip():
                sample = formulas.parse_sample(data["sample"])
                rows = len(next(iter(sample.values())))
                found = formulas.evaluate(spec, sample)
                result = None if found is None else _shown(found)
        except formulas.FormulaError as error:
            return reason_response(request._request, 400, error.code)
        return Response({"formula": formula, "explanation": explanation, "result": result, "sample_rows": rows})

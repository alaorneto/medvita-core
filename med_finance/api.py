"""REST API of the finance app, under ``/api/v1/o/<org>/apps/med_finance/``.

Amounts are integers of centavos. Creating a charge and receiving a payment accept
``Idempotency-Key`` (required); receiving needs ``If-Match`` with the charge revision. The
accounts payable (#235) follow the same rules: creating a bill and paying it take
``Idempotency-Key``, paying takes the bill's revision in ``If-Match``.
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils.translation import gettext
from rest_framework.response import Response

from skeleton.api.openapi import BOOLEAN, INTEGER, Operation, array, obj, results, string
from skeleton.api.openapi import UUID as UUID_SCHEMA
from skeleton.api.views import request_fields
from skeleton.service_api import InvalidInput

from .api_support import SCOPE_READ, SCOPE_WRITE, ScopedAPI, cursor_page, dto_schema
from .service_api import (
    BillDetail,
    BillInfo,
    BillPaymentInfo,
    ChargeDetail,
    ChargeInfo,
    ChargeItemInput,
    FinanceService,
    PaymentInfo,
    PriceItemInfo,
    ReceiptInfo,
    SupplierInfo,
)


def _json(value: Any) -> Any:
    if dataclasses.is_dataclass(value):
        return {field.name: _json(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, tuple | list):
        return [_json(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def _key(request: Any) -> str:
    key = (request.headers.get("Idempotency-Key") or "").strip()
    if not key:
        raise InvalidInput({"Idempotency-Key": [gettext("Envie o cabeçalho Idempotency-Key.")]})
    return key[:150]


def _if_match(request: Any) -> int:
    header = request.headers.get("If-Match", "").strip().removeprefix("W/")
    try:
        return int(header.strip('"'))
    except ValueError:
        raise InvalidInput({"If-Match": [gettext("Envie a revisão atual no cabeçalho If-Match.")]}) from None


def _fields(request: Any, allowed: tuple[str, ...]) -> dict[str, Any]:
    fields = request_fields(request)
    unknown = sorted(set(fields) - set(allowed))
    if unknown:
        raise InvalidInput({name: [gettext("Campo não aceito.")] for name in unknown})
    return fields


def _uuid(value: Any, field: str) -> UUID | None:
    if value in (None, ""):
        return None
    try:
        return UUID(str(value))
    except ValueError:
        raise InvalidInput({field: [gettext("Identificador inválido.")]}) from None


def _int(value: Any, field: str, default: int | None = None) -> int | None:
    if value in (None, ""):
        return default
    if type(value) is int:
        return value
    raise InvalidInput({field: [gettext("Informe um número inteiro (centavos).")]})


CHARGE_INPUT = obj(
    {
        "patient": UUID_SCHEMA,
        "items": array(
            obj(
                {
                    "code": string(),
                    "description": string(),
                    "quantity": INTEGER,
                    "unit_amount": INTEGER,
                    "discount_amount": INTEGER,
                },
                required=(),
            )
        ),
        "payer_name": string(),
        "payer_document": string(),
        "note": string(),
        "confirm": BOOLEAN,
    },
    required=("items",),
)
PAYMENT_INPUT = obj(
    {"method": string(), "amount": INTEGER, "installments": INTEGER, "authorization_code": string()},
    required=("method", "amount"),
)


class PriceItemsAPI(ScopedAPI):
    token_methods = ("GET",)
    token_scopes = {"GET": SCOPE_READ}
    openapi = {
        "GET": Operation(
            "Itens da tabela de preços",
            lambda: results(dto_schema(PriceItemInfo)),
            query=(("q", string(), "Código ou descrição"),),
            scope=SCOPE_READ,
        )
    }

    def get(self, request, organization_id):
        rows = FinanceService().price_items(actor=request.user, query=request.query_params.get("q", "")[:100])
        return Response({"results": _json(rows)})


class ChargesAPI(ScopedAPI):
    token_methods = ("GET", "POST")
    token_scopes = {"GET": SCOPE_READ, "POST": SCOPE_WRITE}
    openapi = {
        "GET": Operation(
            "Contas a receber",
            lambda: cursor_page(dto_schema(ChargeInfo)),
            query=(
                ("patient", UUID_SCHEMA, "Paciente"),
                ("status", string(), "Situação"),
                ("cursor", string(), "Cursor devolvido pela página anterior"),
                ("page_size", INTEGER, "Tamanho da página"),
            ),
            scope=SCOPE_READ,
        ),
        "POST": Operation(
            "Abertura de conta, valores em centavos (exige Idempotency-Key)",
            lambda: dto_schema(ChargeDetail),
            status=201,
            request=CHARGE_INPUT,
            etag=True,
            scope=SCOPE_WRITE,
        ),
    }

    def get(self, request, organization_id):
        params = request.query_params
        size = params.get("page_size", "")
        page = FinanceService().charges(
            actor=request.user,
            patient_id=_uuid(params.get("patient"), "patient"),
            status=params.get("status") or None,
            cursor=params.get("cursor") or None,
            page_size=int(size) if size.isdigit() else 50,
        )
        return Response({"results": _json(page.items), "next_cursor": page.next_cursor})

    def post(self, request, organization_id):
        fields = _fields(request, ("patient", "items", "payer_name", "payer_document", "note", "confirm"))
        items = fields.get("items")
        if not isinstance(items, list) or not items:
            raise InvalidInput({"items": [gettext("Informe os itens.")]})
        inputs = []
        for item in items:
            if not isinstance(item, dict) or set(item) - {
                "code",
                "description",
                "quantity",
                "unit_amount",
                "discount_amount",
            }:
                raise InvalidInput({"items": [gettext("Item com campo não aceito.")]})
            inputs.append(
                ChargeItemInput(
                    code=str(item.get("code") or ""),
                    description=str(item.get("description") or ""),
                    quantity=_int(item.get("quantity"), "quantity", 1),
                    unit_amount=_int(item.get("unit_amount"), "unit_amount"),
                    discount_amount=_int(item.get("discount_amount"), "discount_amount", 0),
                )
            )
        with transaction.atomic():
            detail = FinanceService().create_charge(
                actor=request.user,
                patient_id=_uuid(fields.get("patient"), "patient"),
                items=tuple(inputs),
                payer_name=str(fields.get("payer_name") or ""),
                payer_document=str(fields.get("payer_document") or ""),
                note=str(fields.get("note") or ""),
                confirm=fields.get("confirm", True) is not False,
                idempotency_key=_key(request),
            )
        response = Response(_json(detail), status=201)
        response["ETag"] = f'"{detail.charge.revision}"'
        return response


class ChargeAPI(ScopedAPI):
    token_methods = ("GET",)
    token_scopes = {"GET": SCOPE_READ}
    openapi = {"GET": Operation("Detalhe da conta", lambda: dto_schema(ChargeDetail), etag=True, scope=SCOPE_READ)}

    def get(self, request, organization_id, charge_id):
        detail = FinanceService().charge(actor=request.user, charge_id=charge_id)
        response = Response(_json(detail))
        response["ETag"] = f'"{detail.charge.revision}"'
        return response


class PaymentsAPI(ScopedAPI):
    token_methods = ("GET", "POST")
    token_scopes = {"GET": SCOPE_READ, "POST": SCOPE_WRITE}
    openapi = {
        "GET": Operation("Pagamentos da conta", lambda: results(dto_schema(PaymentInfo)), scope=SCOPE_READ),
        "POST": Operation(
            "Recebimento, valor em centavos (exige Idempotency-Key e a revisão da conta em If-Match)",
            lambda: dto_schema(PaymentInfo),
            status=201,
            request=PAYMENT_INPUT,
            if_match=True,
            scope=SCOPE_WRITE,
        ),
    }

    def get(self, request, organization_id, charge_id):
        return Response({"results": _json(FinanceService().payments(actor=request.user, charge_id=charge_id))})

    def post(self, request, organization_id, charge_id):
        revision = _if_match(request)
        fields = _fields(request, ("method", "amount", "installments", "authorization_code"))
        with transaction.atomic():
            payment = FinanceService().register_payment(
                actor=request.user,
                charge_id=charge_id,
                method=str(fields.get("method") or ""),
                amount=_int(fields.get("amount"), "amount"),
                installments=_int(fields.get("installments"), "installments", 1),
                authorization_code=str(fields.get("authorization_code") or ""),
                expected_revision=revision,
                idempotency_key=_key(request),
            )
        return Response(_json(payment), status=201)


class ReceiptAPI(ScopedAPI):
    token_methods = ("GET",)
    token_scopes = {"GET": SCOPE_READ}
    openapi = {"GET": Operation("Recibo", lambda: dto_schema(ReceiptInfo), scope=SCOPE_READ)}

    def get(self, request, organization_id, receipt_id):
        return Response(_json(FinanceService().receipt(actor=request.user, receipt_id=receipt_id)))


# ------------------------------------------------------------------------------ accounts payable (#235)

BILL_INPUT = obj(
    {
        "supplier": UUID_SCHEMA,
        "description": string(),
        "category": string(),
        "amount": INTEGER,
        "due_date": string(),
        "issue_date": string(),
        "installments": INTEGER,
        "document_number": string(),
        "barcode": string(),
        "note": string(),
    },
    required=("supplier", "description", "category", "amount", "due_date"),
)
BILL_PAYMENT_INPUT = obj(
    {
        "method": string(),
        "amount": INTEGER,
        "interest_amount": INTEGER,
        "discount_amount": INTEGER,
        "paid_on": string(),
    },
    required=("method", "amount"),
)
BILL_FIELDS = (
    "supplier",
    "description",
    "category",
    "amount",
    "due_date",
    "issue_date",
    "installments",
    "document_number",
    "barcode",
    "note",
)


def _date(value: Any, field: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise InvalidInput({field: [gettext("Informe uma data válida (AAAA-MM-DD).")]}) from None


class BillsAPI(ScopedAPI):
    token_methods = ("GET", "POST")
    token_scopes = {"GET": SCOPE_READ, "POST": SCOPE_WRITE}
    openapi = {
        "GET": Operation(
            "Contas a pagar",
            lambda: cursor_page(dto_schema(BillInfo)),
            query=(
                ("status", string(), "Situação"),
                ("outstanding", BOOLEAN, "Só as em aberto ou parciais"),
                ("due_from", string(), "Vencimento de (AAAA-MM-DD)"),
                ("due_to", string(), "Vencimento até (AAAA-MM-DD)"),
                ("supplier", UUID_SCHEMA, "Fornecedor"),
                ("category", string(), "Categoria de despesa"),
                ("cursor", string(), "Cursor devolvido pela página anterior"),
                ("page_size", INTEGER, "Tamanho da página"),
            ),
            scope=SCOPE_READ,
        ),
        "POST": Operation(
            "Lançamento de conta a pagar, ou das parcelas, valores em centavos (exige Idempotency-Key)",
            lambda: results(dto_schema(BillInfo)),
            status=201,
            request=BILL_INPUT,
            scope=SCOPE_WRITE,
        ),
    }

    def get(self, request, organization_id):
        params = request.query_params
        size = params.get("page_size", "")
        page = FinanceService().bills(
            actor=request.user,
            status=params.get("status") or None,
            outstanding=params.get("outstanding") in ("1", "true"),
            start=_date(params.get("due_from"), "due_from"),
            end=_date(params.get("due_to"), "due_to"),
            supplier_id=_uuid(params.get("supplier"), "supplier"),
            category=params.get("category", "")[:80],
            cursor=params.get("cursor") or None,
            page_size=int(size) if size.isdigit() else 50,
        )
        return Response({"results": _json(page.items), "next_cursor": page.next_cursor})

    def post(self, request, organization_id):
        fields = _fields(request, BILL_FIELDS)
        with transaction.atomic():
            bills = FinanceService().create_bill(
                actor=request.user,
                supplier_id=_uuid(fields.get("supplier"), "supplier"),
                description=str(fields.get("description") or ""),
                category=str(fields.get("category") or ""),
                amount=_int(fields.get("amount"), "amount"),
                due_date=_date(fields.get("due_date"), "due_date"),
                issue_date=_date(fields.get("issue_date"), "issue_date"),
                installments=_int(fields.get("installments"), "installments", 1),
                document_number=str(fields.get("document_number") or ""),
                barcode=str(fields.get("barcode") or ""),
                note=str(fields.get("note") or ""),
                idempotency_key=_key(request),
            )
        return Response({"results": _json(bills)}, status=201)


class BillAPI(ScopedAPI):
    token_methods = ("GET",)
    token_scopes = {"GET": SCOPE_READ}
    openapi = {
        "GET": Operation("Detalhe da conta a pagar", lambda: dto_schema(BillDetail), etag=True, scope=SCOPE_READ)
    }

    def get(self, request, organization_id, bill_id):
        detail = FinanceService().bill(actor=request.user, bill_id=bill_id)
        response = Response(_json(detail))
        response["ETag"] = f'"{detail.bill.revision}"'
        return response


class BillPaymentsAPI(ScopedAPI):
    token_methods = ("GET", "POST")
    token_scopes = {"GET": SCOPE_READ, "POST": SCOPE_WRITE}
    openapi = {
        "GET": Operation("Pagamentos da conta a pagar", lambda: results(dto_schema(BillPaymentInfo)), scope=SCOPE_READ),
        "POST": Operation(
            "Pagamento de conta a pagar, valores em centavos (exige Idempotency-Key e a revisão em If-Match)",
            lambda: dto_schema(BillPaymentInfo),
            status=201,
            request=BILL_PAYMENT_INPUT,
            if_match=True,
            scope=SCOPE_WRITE,
        ),
    }

    def get(self, request, organization_id, bill_id):
        detail = FinanceService().bill(actor=request.user, bill_id=bill_id)
        return Response({"results": _json(detail.payments)})

    def post(self, request, organization_id, bill_id):
        revision = _if_match(request)
        fields = _fields(request, ("method", "amount", "interest_amount", "discount_amount", "paid_on"))
        with transaction.atomic():
            payment = FinanceService().pay_bill(
                actor=request.user,
                bill_id=bill_id,
                method=str(fields.get("method") or ""),
                amount=_int(fields.get("amount"), "amount"),
                interest_amount=_int(fields.get("interest_amount"), "interest_amount", 0),
                discount_amount=_int(fields.get("discount_amount"), "discount_amount", 0),
                paid_on=_date(fields.get("paid_on"), "paid_on"),
                expected_revision=revision,
                idempotency_key=_key(request),
            )
        return Response(_json(payment), status=201)


class SuppliersAPI(ScopedAPI):
    """The suppliers of the wallets read; the search by name or document is left to the pages (POST)."""

    token_methods = ("GET",)
    token_scopes = {"GET": SCOPE_READ}
    openapi = {
        "GET": Operation(
            "Fornecedores",
            lambda: results(dto_schema(SupplierInfo)),
            query=(("active", BOOLEAN, "Só os ativos"),),
            scope=SCOPE_READ,
        )
    }

    def get(self, request, organization_id):
        active = True if request.query_params.get("active") in ("1", "true") else None
        return Response({"results": _json(FinanceService().suppliers(actor=request.user, active=active))})

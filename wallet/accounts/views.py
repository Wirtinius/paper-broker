import json
from uuid import UUID

from django import forms
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views import View

from accounts import faults, service, store
from accounts.balance import count


class DepositForm(forms.Form):
    deposit = forms.UUIDField()  # made by the client, so a repeated request is recognised
    amount = forms.IntegerField(min_value=1, max_value=100_000_00)


class FaultForm(forms.Form):
    step = forms.ChoiceField(choices=[(s, s) for s in ("now", "hold", "charge", "release")])
    moment = forms.ChoiceField(choices=[(m, m) for m in ("before", "after")])


def read(request: HttpRequest, form: type[forms.Form]) -> forms.Form:
    try:
        data = json.loads(request.body)
    except ValueError:
        data = {}
    return form(data if isinstance(data, dict) else {})


def refuse(form: forms.Form) -> JsonResponse:
    return JsonResponse({"error": "Wrong input", "fields": form.errors}, status=400)


def down(account: UUID) -> JsonResponse | None:
    fault = faults.describe(account)
    if fault and fault["broken"]:
        return JsonResponse({"error": "The wallet is down", "fault": fault}, status=503)
    return None


def show(account: UUID, version: int | None = None, status: int = 200) -> JsonResponse:
    history = store.load(account)[:version]
    balance = count(history)
    body = {
        "version": len(history),
        "free": balance.free,
        "held": sum(balance.held.values()),
        "spent": balance.spent,
        "fault": faults.describe(account),
    }
    return JsonResponse(body, status=status)


class Account(View):
    """The balance now, or after the first events: ?version=3"""

    def get(self, request: HttpRequest, account: UUID) -> JsonResponse:
        version = request.GET.get("version", "")
        return down(account) or show(account, int(version) if version.isdecimal() else None)


class Deposits(View):
    def post(self, request: HttpRequest, account: UUID) -> JsonResponse:
        form = read(request, DepositForm)
        if not form.is_valid():
            return refuse(form)
        if answer := down(account):
            return answer
        try:
            event = service.deposit(account, str(form.cleaned_data["deposit"]), form.cleaned_data["amount"])
        except service.Full:
            return JsonResponse({"error": "This account is full. Start with an empty one."}, status=409)
        except service.Busy:
            return JsonResponse({"error": "Too many requests for this account at once. Try again."}, status=409)
        return show(account, status=201 if event else 200)


class FaultSwitch(View):
    def put(self, request: HttpRequest, account: UUID) -> JsonResponse:
        form = read(request, FaultForm)
        if not form.is_valid():
            return refuse(form)
        faults.plan(account, **form.cleaned_data)
        return JsonResponse({"fault": faults.describe(account)})

    def delete(self, request: HttpRequest, account: UUID) -> JsonResponse:
        return JsonResponse({"fault": None, "knocks": faults.repair(account)})


def health(request: HttpRequest) -> JsonResponse:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})

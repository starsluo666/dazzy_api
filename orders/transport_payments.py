"""A separately registered Huifu Pro fare payment after verified delayed settlement.

Lock order: order -> settlement/plan -> distribution -> shared platform pool.
Queries never start a transfer. Registration commits before any payment call.
"""
from dataclasses import asdict
import time
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from providers.income_wallet import credit_distribution, hold_distribution_wallet
from .balance_payment_gateway import BalancePaymentIntent, HuifuBalancePaymentGateway, payment_payload
from .distribution_preflight import DistributionBlocked
from .distribution_transport import DistributionEvidenceConflict, DistributionUncertain
from .distributions import _scope, _snapshot
from .huifu import HuifuPaymentConfig
from .models import ProviderOrder, ProviderOrderDistribution, ProviderOrderDistributionObservation, ProviderTransportPayment
from .wallet_distributions import _locked_pool, _policy, conflict_result, pool_scope, reconcile_pool, rollout_start


def _intent(policy, merchant, receiver, amount, date, seq):
    return BalancePaymentIntent(
        req_date=date, req_seq_id=seq, merchant_id=merchant, receiver_id=receiver, amount=amount,
        out_acct_id=policy["acct_id"], fee_mode=policy["fee_mode"],
        transfer_type=policy["transfer_type"], risk_ip=policy["risk_ip"],
    )


def fare_policy(order, config, receiver, amount):
    policy = _policy(config, amount, transport=True)
    if not order.paid_at or order.paid_at < rollout_start():
        raise DistributionBlocked("wallet_historical")
    payment_payload(_intent(policy, config.merchant_id, receiver, amount,
                            timezone.localdate().strftime("%Y%m%d"), "validation"))
    return policy


def _locked_request(order_no, config):
    order = ProviderOrder.objects.select_for_update().get(order_no=order_no)
    if not settings.HUIFU_PROVIDER_DISTRIBUTION_ENABLED:
        raise DistributionBlocked("configuration")
    current = _snapshot(order, config, now=timezone.now())
    record = ProviderOrderDistribution.objects.select_for_update().get(settlement__order=order)
    snap = record.snapshot
    if not current.get("transport_amount") or any(snap.get(k) != v for k, v in current.items()):
        raise DistributionBlocked("snapshot_changed")
    if hasattr(record, "transport_payment"):
        return record, None
    if (record.route != "delayed" or record.split_status != "succeeded" or record.status != "processing"
            or not record.gateway_trade_no or record.evidence_conflict_code or record.attention_reason
            or record.observations.filter(kind="query").order_by("-pk").values_list("status", flat=True).first() != "succeeded"):
        raise DistributionBlocked("local_conditions")
    pool = _locked_pool(pool_scope(config, snap["transport_policy"]["acct_id"]))
    return record, pool


def execute_transport_payment(order_no):
    if transaction.get_connection().in_atomic_block:
        raise ValidationError("交通费付款必须在独立事务外运行。")
    config = HuifuPaymentConfig.from_settings()
    with transaction.atomic():
        record, pool = _locked_request(order_no, config)
        if pool is None:
            return record, False
        generation, pool_id = pool.generation, pool.pk
        snap = record.snapshot
    gateway = HuifuBalancePaymentGateway(config, allow_submit=True)
    started = time.monotonic()
    balance = gateway.platform_balance(snap["transport_policy"]["acct_id"])
    with transaction.atomic():
        record, pool = _locked_request(order_no, config)
        if pool is None:
            return record, False
        if (record.snapshot != snap or pool.pk != pool_id or pool.generation != generation
                or time.monotonic() - started > 30):
            raise DistributionBlocked("snapshot_changed")
        amount = snap["transport_amount"]
        if balance["available_amount"] < amount:
            raise DistributionBlocked("wallet_funds")
        date, seq = timezone.localdate().strftime("%Y%m%d"), "PT" + uuid.uuid4().hex[:30]
        intent = _intent(snap["transport_policy"], config.merchant_id, snap["receiver_id"], amount, date, seq)
        payment_payload(intent)
        ProviderTransportPayment.objects.create(
            distribution=record, req_date=date, req_seq_id=seq,
            snapshot={"intent": asdict(intent), "scope": snap["scope"],
                      "confirmation": record.gateway_trade_no,
                      "funds_query_digest": balance["response_digest"],
                      "funds_available_amount": balance["available_amount"],
                      "funds_checked_at": timezone.now().isoformat()},
        )
        record.funding_pool, record.funds_reserved_amount = pool, amount
        record.status = "submitting"
        record.last_queried_at = None
        record.save()
        pool.generation += 1
        pool.save()
    try:
        result = gateway.pay(intent)
    except DistributionEvidenceConflict as exc:
        result = conflict_result(exc)
    except Exception:
        result = {"status": "unknown"}
    return _save(record.pk, result, queried=False), True


def query_transport_payment(record, config):
    child = getattr(record, "transport_payment", None)
    if child is None:
        return record
    snap = record.snapshot
    intent = _intent(snap["transport_policy"], config.merchant_id, snap["receiver_id"],
                     snap["transport_amount"], child.req_date, child.req_seq_id)
    if (asdict(intent) != child.snapshot["intent"] or child.snapshot["scope"] != _scope(config)
            or child.snapshot["confirmation"] != record.gateway_trade_no
            or record.funds_reserved_amount != intent.amount):
        raise ValidationError("交通费付款流水与原始快照不符，禁止入账。")
    try:
        result = HuifuBalancePaymentGateway(config).query(intent, known_trade_no=child.gateway_trade_no)
    except DistributionEvidenceConflict as exc:
        result = conflict_result(exc)
    except DistributionUncertain:
        result = {"status": "unknown"}
    return _save(record.pk, result, queried=True)


@transaction.atomic
def _save(record_id, result, *, queried):
    record = ProviderOrderDistribution.objects.select_for_update().get(pk=record_id)
    child = ProviderTransportPayment.objects.select_for_update().get(distribution=record)
    state = result["status"]
    terminal = child.status in ("succeeded", "failed")
    conflict = result.get("evidence_conflict_code", "")
    if queried and state == "succeeded":
        if result.get("channel_fee_amount") != 0:
            conflict = "transport_fee_conflict"
        elif child.gateway_trade_no and child.gateway_trade_no != result["gateway_trade_no"]:
            conflict = "transport_trade_conflict"
    if queried and terminal and state in ("succeeded", "failed") and child.status != state:
        conflict = "transport_terminal_conflict"
    ProviderOrderDistributionObservation.objects.create(
        distribution=record, kind="pt_query" if queried else "pt_send", status=state,
        response_code=result.get("response_code", ""), response_digest=result.get("response_digest", ""),
        reason_code=conflict,
    )
    if conflict:
        record.evidence_conflict_code = record.evidence_conflict_code or conflict
        record.attention_reason = "交通费付款证据或手续费不一致，已暂停出款，请人工核账。"
        if not terminal:
            record.status = child.status = "unknown"
            child.save()
    elif not record.evidence_conflict_code and not terminal:
        child.status = record.status = state
        child.response_code = result.get("response_code", "")
        child.response_digest = result.get("response_digest", "")
        record.attention_reason = {
            "unknown": "交通费付款结果待核实，仅可查询原流水。",
        }.get(state, "")
        if queried and state == "succeeded":
            child.gateway_trade_no = result["gateway_trade_no"]
            child.succeeded_at = timezone.now()
            record.account_payment_fee_amount = result["channel_fee_amount"]
        child.save()
    record.save()
    reconcile_pool(record)
    if record.evidence_conflict_code:
        hold_distribution_wallet(record)
    elif queried and state == "succeeded" and record.status == "succeeded":
        credit_distribution(record)
    return record


def transport_summary(record):
    if not record.split_status:
        return {}
    child = getattr(record, "transport_payment", None)
    return {
        "split_status": record.split_status,
        "split_status_label": record.Status(record.split_status).label,
        "refund_fee_amount": record.snapshot.get("refund_fee_amount"),
        "provider_split_amount": record.snapshot["provider_split_amount"],
        "transport_amount": record.snapshot["transport_amount"],
        "transport_status": child.status if child else "not_started",
        "transport_status_label": {
            "submitting": "已登记", "processing": "处理中", "succeeded": "已到账",
            "failed": "失败，待核账", "unknown": "结果待核实",
        }[child.status] if child else "未发起",
        "transport_req_date": child.req_date if child else "",
        "transport_req_seq_id": child.req_seq_id if child else "",
        "transport_response_code": child.response_code if child else "",
    }

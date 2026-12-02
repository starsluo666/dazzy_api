#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  printf '%s\n' '用法：sudo bash inspect_provider_preflight.sh 订单号 [--with-channel-query]'
  printf '%s\n' '默认读取运行容器和订单记录。加参数后另做一次汇付原支付查单。'
  exit 0
fi
if [[ ! "${1:-}" =~ ^DZY[0-9]+$ ]] || (( $# > 2 )) ||
    [[ $# == 2 && "$2" != "--with-channel-query" ]]; then
  printf '%s\n' '用法：sudo bash inspect_provider_preflight.sh 订单号 [--with-channel-query]' >&2
  exit 2
fi

order_no="$1"
channel_query="${2:-}"
project="${DAZZY_INSPECT_COMPOSE_PROJECT:-dazzy-prod}"

running_containers() {
  docker ps --quiet \
    --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.service=$1"
}

inspect_container() {
  local container="$1" service="$2" read_order="$3"
  printf '\n[%s]\n' "$service"
  docker inspect --format 'image_id={{.Image}} started_at_utc={{.State.StartedAt}}' "$container" || return
  docker exec -i -w /app "$container" python -B - "$order_no" "$read_order" "$channel_query" <<'PY'
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys

logging.disable(logging.CRITICAL)
os.environ["PGOPTIONS"] = "-c default_transaction_read_only=on -c statement_timeout=5000"

def report(kind, data):
    print(f"{kind}={json.dumps(data, ensure_ascii=True, default=str)}", flush=True)

def gateway_version():
    path = Path("orders/distribution_gateway.py")
    if not path.is_file():
        return {"gateway_source": "missing"}
    source = path.read_bytes().replace(b"\r\n", b"\n")
    header = f"blob {len(source)}\0".encode()
    digest = hashlib.sha1(header + source, usedforsecurity=False).hexdigest()
    versions = {
        "fdebb2927170d5ceb63f2346e3f4d0091220d90a": "matches_fc98a23",
        "9d566e235bd5e2eaf6d326a45b1ef8329f5a9178": "matches_before_fc98a23",
    }
    return {"gateway_git_blob": digest, "gateway_source": versions.get(digest, "other_version")}

def flag(value, allowed):
    if value is None or value == "":
        return "missing"
    return value if isinstance(value, str) and value in allowed else "invalid"

def describe_fee_flag(fee):
    """Show small enum values and their JSON type without exposing arbitrary content."""
    if "fee_flag" not in fee:
        return {"type": "absent"}
    value = fee["fee_flag"]
    details = {"type": type(value).__name__}
    if isinstance(value, str):
        details["length"] = len(value)
        if len(value) <= 8 and re.fullmatch(r"[ \t\r\n]*[A-Za-z0-9_.+\-]{0,3}[ \t\r\n]*", value):
            details["value"] = value
    elif value is None or type(value) is bool:
        details["value"] = value
    elif type(value) in (int, float) and -999 <= value <= 999:
        details["value"] = value
    return details

def inspect_payment(payment):
    from orders.distribution_gateway import json_object, money
    from orders.distribution_transport import DistributionUncertain, sdk_call
    from orders.huifu import HuifuPaymentConfig

    if not payment or not all(
        (payment.req_date, payment.req_seq_id, payment.gateway_trade_no, payment.gateway_merchant_id)
    ) or payment.channel not in {"wechat", "alipay"}:
        return {"status": "missing_original_payment_or_unsupported_channel"}

    config = HuifuPaymentConfig.from_settings()
    if config.merchant_id != payment.gateway_merchant_id:
        return {"status": "configured_merchant_differs_from_original_payment"}

    original = {
        "huifu_id": payment.gateway_merchant_id,
        "req_date": payment.req_date,
        "req_seq_id": payment.req_seq_id,
    }
    data = sdk_call("payment_query", original, config)
    result = {"status": "signature_verified", "resp_code": data["resp_code"]}
    if data["resp_code"] != "00000000":
        return result
    expected = {**original, "hf_seq_id": payment.gateway_trade_no}
    mismatches = [key for key, value in expected.items() if data.get(key) != value]
    if mismatches:
        return {**result, "original_payment_mismatches": mismatches}

    def safe_amount(value):
        if value is None or value == "":
            return "missing"
        try:
            return money(value)
        except DistributionUncertain:
            return "invalid"

    result.update(
        trans_stat=flag(data.get("trans_stat"), ("P", "S", "F", "I")),
        delay_acct_flag=flag(data.get("delay_acct_flag"), ("Y", "N")),
        trans_amount_cents=safe_amount(data.get("trans_amt")),
        unconfirm_amount_cents=safe_amount(data.get("unconfirm_amt")),
    )
    fee_payload = data.get("payment_fee")
    if fee_payload is None or fee_payload == "":
        return {**result, "payment_fee": "missing"}
    try:
        fee = json_object(fee_payload)
    except DistributionUncertain:
        return {**result, "payment_fee": "invalid"}
    bearer = fee.get("fee_huifu_id")
    if bearer is None or bearer == "":
        bearer_check = "missing"
    elif not isinstance(bearer, str) or len(bearer) > 32:
        bearer_check = "invalid"
    else:
        snapshot = payment.distribution_cohort
        merchant = snapshot.get("merchant_id") if isinstance(snapshot, dict) else None
        bearer_check = "snapshot_missing" if not merchant else ("matches" if bearer == merchant else "differs")
    return {
        **result,
        "fee_flag": flag(fee.get("fee_flag"), ("1", "2")),
        "fee_flag_wire": describe_fee_flag(fee),
        "fee_bearer_vs_snapshot": bearer_check,
        "fee_amount_cents": safe_amount(fee.get("fee_amount")),
    }

def local_order(order_no):
    from django.db import connection, transaction
    from orders.models import (
        ProviderOrder, ProviderOrderDistribution, ProviderOrderDistributionPreflight,
        ProviderOrderPaymentOrder, ProviderOrderSettlementPlan,
    )

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        order_id = ProviderOrder.objects.filter(order_no=order_no).values_list("pk", flat=True).first()
        if order_id is None:
            return {"order_found": False}, None

        payment = ProviderOrderPaymentOrder.objects.filter(order_id=order_id).only(
            "status", "channel", "payable_amount", "delay_acct_flag", "distribution_cohort",
            "req_date", "req_seq_id", "gateway_trade_no", "gateway_merchant_id",
        ).first()
        local_payment = None
        if payment:
            snapshot = payment.distribution_cohort if isinstance(payment.distribution_cohort, dict) else {}
            local_payment = {
                "status": payment.status,
                "channel": payment.channel,
                "delay_acct_flag": flag(payment.delay_acct_flag, ("Y", "N")),
                "payable_amount_cents": payment.payable_amount,
                "snapshot_fee_flag": flag(snapshot.get("fee_flag"), ("1", "2")),
            }
        preflight = ProviderOrderDistributionPreflight.objects.filter(settlement__order_id=order_id).values(
            "status", "reason_code", "failure_count", "checked_at", "next_retry_at",
        ).first()
        distribution = ProviderOrderDistribution.objects.filter(settlement__order_id=order_id).values(
            "status", "route", "evidence_conflict_code",
        ).first()
        plan = ProviderOrderSettlementPlan.objects.filter(settlement__order_id=order_id).values(
            "paid_amount", "refunded_amount", "provider_amount", "platform_amount",
        ).first()
    return {
        "order_found": True, "payment": local_payment, "preflight": preflight,
        "distribution": distribution, "settlement_plan_cents": plan,
    }, payment

order_no, read_order, query_flag = sys.argv[1:]
report("code", gateway_version())
if read_order == "yes":
    try:
        import django
        django.setup()
        from django.conf import settings

        report("execution_config", {
            "income_jobs_enabled": settings.HUIFU_PROVIDER_INCOME_JOBS_ENABLED,
            "distribution_enabled": settings.HUIFU_PROVIDER_DISTRIBUTION_ENABLED,
        })
        order_report, payment = local_order(order_no)
        report("local", order_report)
    except Exception as exc:
        report("local", {"status": "lookup_failed", "error_type": type(exc).__name__})
        raise SystemExit(1)
    if query_flag == "--with-channel-query" and order_report["order_found"]:
        try:
            report("huifu", inspect_payment(payment))
        except Exception as exc:
            report("huifu", {"status": "query_not_verified", "error_type": type(exc).__name__})
            raise SystemExit(1)
PY
}

api_ids="$(running_containers api)"
worker_ids="$(running_containers worker)"
if [[ -z "$api_ids" && -z "$worker_ids" ]]; then
  printf '%s\n' '没有找到运行中的 DAZZY API 或 Worker。请在生产 Docker 主机执行。' >&2
  exit 1
fi

# Query once, using the same environment as automatic preflight when possible.
query_container="${worker_ids%%$'\n'*}"
query_container="${query_container:-${api_ids%%$'\n'*}}"
result=0
for service in api worker; do
  if [[ "$service" == api ]]; then
    ids="$api_ids"
  else
    ids="$worker_ids"
  fi
  if [[ -z "$ids" ]]; then
    printf '\n[%s]\nstatus=not_running\n' "$service"
    continue
  fi
  while IFS= read -r container; do
    read_order=no
    [[ "$container" != "$query_container" ]] || read_order=yes
    inspect_container "$container" "$service" "$read_order" || result=1
  done <<< "$ids"
done
exit "$result"

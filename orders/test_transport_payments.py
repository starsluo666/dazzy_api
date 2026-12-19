"""Offline, signed SDK responses for one external charge and two settlement legs."""
import json
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command, CommandError
from django.db import transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from providers.models import ProviderIncomeEntry, ProviderIncomeWallet
from providers.tasks import process_income_transfers
from providers.test_huifu_user_transport import signed_http_response
from . import cancellations, test_distributions as fx
from .balance_payment_gateway import HuifuBalancePaymentGateway
from .distribution_transport import DistributionUncertain
from .distributions import execute_distribution, payment_cohort, query_distribution
from .models import ProviderOrderDistribution
from .services import _apply_settlement_amounts, _complete_provider_order_refund, _settlement_amounts
from .test_wallet_distributions import SETTINGS


@override_settings(**{**SETTINGS, "HUIFU_PROVIDER_TRANSPORT_PAYMENT_ENABLED": True,
                      "HUIFU_PROVIDER_INCOME_JOBS_ENABLED": True, "HUIFU_FEE_FLAG": "2",
                      "HUIFU_PROVIDER_BALANCE_PAYMENT_ENABLED": False})
class TransportPaymentTests(TransactionTestCase):
    def setUp(self):
        fx.DistributionStateTests.setUp(self)
        for obj in (self.order, self.payment):
            obj.service_fee_amount = 8000
            obj.transport_fee_amount = 2000
            obj.save()
        self.payment.distribution_cohort = payment_cohort(
            self.order, self.allocation, self.config, now=self.now,
        )
        self.payment.save()
        _apply_settlement_amounts(self.settlement, _settlement_amounts(self.order, Decimal("30")))
        self.settlement.save()
        self.no = self.order.order_no
        self.calls = []
        self.fee = "0.00"
        self.unconfirmed = "99.65"
        self.available = "1000.00"
        self.pay_state = "S"
        self.fail_submit = False
        self.refund_fee = "0.28"
        self.before_balance = None
        self.guard = patch("requests.sessions.Session.send", side_effect=AssertionError("no real HTTP"))
        self.guard.start()
        self.addCleanup(self.guard.stop)
        post = patch("requests.sessions.Session.post", side_effect=self.respond)
        post.start()
        self.addCleanup(post.stop)

    def respond(self, url, **kwargs):
        self.assertFalse(transaction.get_connection().in_atomic_block)
        req = kwargs["json"]["data"]
        endpoint = url.split("/trade/")[1]
        self.calls.append(endpoint)
        data = {**req, "resp_code": "00000000", "trans_stat": "S"}
        if endpoint == "payment/scanpay/query":
            data.update(hf_seq_id=self.payment.gateway_trade_no, delay_acct_flag="Y",
                        trans_amt="100.00", unconfirm_amt=self.unconfirmed,
                        payment_fee=json.dumps({"fee_flag": 2, "fee_amount": "0.35"}))
        elif endpoint == "payment/scanpay/refundquery":
            data.update(org_hf_seq_id="REFUND-HF", ord_amt="80.00", actual_ref_amt="80.00",
                        fee_amount=self.refund_fee)
        elif endpoint.startswith("payment/delaytrans/"):
            record = ProviderOrderDistribution.objects.get(settlement=self.settlement)
            data = fx.confirm_receipt(record, query=endpoint.endswith("query"), split_fee_amount="0.00")
        elif endpoint == "acctpayment/balance/query":
            if self.before_balance:
                callback, self.before_balance = self.before_balance, None
                callback()
            data.update(acctInfo_list=json.dumps([{
                "huifu_id": fx.MERCHANT, "acct_id": "BTEST001", "acct_type": "01", "acct_stat": "N",
                "avl_bal": self.available, "frz_bal": "0.00", "balance_amt": self.available,
            }]))
        elif endpoint in ("acctpayment/pay", "acctpayment/pay/query"):
            child = ProviderOrderDistribution.objects.get(settlement=self.settlement).transport_payment
            if endpoint.endswith("/pay"):
                self.assertEqual(child.req_seq_id, req["req_seq_id"])
                self.assertEqual(req["ord_amt"], "20.00")
                self.assertEqual(req["out_huifu_id"], fx.MERCHANT)
                self.assertEqual(req["out_acct_id"], "BTEST001")
                self.assertEqual(req["delay_acct_flag"], "N")
                if self.fail_submit:
                    raise TimeoutError
                data.update(hf_seq_id="FARE-HF")
            else:
                self.assertEqual(req["org_req_seq_id"], child.req_seq_id)
                data.update(org_hf_seq_id="FARE-HF", trans_stat=self.pay_state)
            data.update(huifu_id=fx.MERCHANT, out_huifu_id=fx.MERCHANT, ord_amt="20.00",
                        delay_acct_flag="N", trans_fee_take_flag="OUT", acct_split_bunch=json.dumps({
                            "acct_infos": [{"huifu_id": fx.USER_ID, "div_amt": "20.00"}],
                            "fee_amt": self.fee, "fee_huifu_id": fx.MERCHANT,
                        }))
        else:
            self.fail(endpoint)
        return signed_http_response(data)

    def split(self):
        record, created = execute_distribution(self.no)
        self.assertTrue(created)
        self.assertEqual(record.status, "processing")
        self.assertEqual(record.snapshot["transport_amount"], 2000)
        record = query_distribution(self.no)
        self.assertEqual(record.split_status, "succeeded")
        self.assertEqual(record.status, "processing")
        self.assertFalse(ProviderIncomeEntry.objects.exists())
        self.assertNotIn("acctpayment/pay", self.calls)
        return record

    def send(self):
        from .transport_payments import execute_transport_payment
        return execute_transport_payment(self.no)

    def test_end_to_end_worker_collects_once_and_credits_once(self):
        record = self.split()
        self.assertEqual(record.snapshot["receivers"], fx.receivers(fx.USER_ID, fx.MERCHANT, 5600, 4365))
        self.assertEqual(record.snapshot["provider_amount"], 7600)
        with patch("providers.tasks.refresh_onboarding"):
            process_income_transfers()
            process_income_transfers()
        self.assertFalse(execute_distribution(self.no)[1])
        self.assertFalse(self.send()[1])
        record = query_distribution(self.no)
        self.assertEqual(record.status, "succeeded")
        self.assertTrue(record.funds_released)
        self.assertEqual(record.account_payment_fee_amount, 0)
        self.assertEqual(ProviderIncomeEntry.objects.get().amount, 7600)
        self.assertEqual(self.calls.count("acctpayment/pay"), 1)
        self.assertEqual(self.calls.count("payment/delaytrans/confirm"), 1)

    def test_actual_split_and_balance_appear_separately_in_bills_and_admin(self):
        from backoffice.serializers import ProviderOrderSettlementSerializer
        from reconciliation.local_records import records_for

        self.split()
        self.send()
        record = query_distribution(self.no)
        child = record.transport_payment
        report = ProviderOrderSettlementSerializer(record.settlement).data["distribution"]
        self.assertEqual((report["provider_split_amount"], report["transport_amount"]), (5600, 2000))
        self.assertEqual(report["transport_req_seq_id"], child.req_seq_id)
        self.assertEqual(report["transport_status"], "succeeded")
        day = timezone.localdate()
        splits = {row["key"][1]: row for row in records_for(self.config, day, "SPLIT_BILL", set())}
        self.assertEqual(splits[record.req_seq_id]["recipients"], {fx.USER_ID: 5600, fx.MERCHANT: 4365})
        self.assertEqual(splits[child.req_seq_id]["recipients"], {fx.USER_ID: 2000})
        rows = records_for(self.config, day, "TRADE_BILL", set())
        self.assertEqual([(row["amount"], row["fee"]) for row in rows if row["kind"] == "balance"], [(2000, 0)])

    def test_ninety_percent_service_share_excludes_full_fare(self):
        _apply_settlement_amounts(self.settlement, _settlement_amounts(self.order, Decimal("10")))
        self.settlement.save()
        record = self.split()
        self.assertEqual(record.snapshot["receivers"], fx.receivers(fx.USER_ID, fx.MERCHANT, 7200, 2765))
        self.send()
        query_distribution(self.no)
        self.assertEqual(ProviderIncomeEntry.objects.get().amount, 9200)

    def test_worker_starts_both_legs_once_for_fresh_settlement(self):
        with patch("providers.tasks.refresh_onboarding"):
            result = process_income_transfers()
            process_income_transfers()
        self.assertEqual(result["distribution_submitted"], 1)
        self.assertEqual(result["balance_payment_submitted"], 1)
        self.assertEqual(self.calls.count("payment/delaytrans/confirm"), 1)
        self.assertEqual(self.calls.count("acctpayment/pay"), 1)
        self.assertEqual(ProviderIncomeEntry.objects.get().amount, 7600)

    def test_repeated_split_success_cannot_clear_failed_fare(self):
        self.split()
        self.send()
        self.pay_state = "F"
        self.assertEqual(query_distribution(self.no).status, "failed")
        self.pay_state = "S"
        record = query_distribution(self.no)
        self.assertEqual(record.evidence_conflict_code, "transport_terminal_conflict")
        self.assertEqual(record.status, "failed")
        self.assertTrue(record.funding_pool.hold_reason)
        self.assertFalse(ProviderIncomeEntry.objects.exists())
        self.assertFalse(self.send()[1])
        self.assertEqual(self.calls.count("acctpayment/pay"), 1)

    def test_query_cannot_start_fare_and_command_requires_explicit_confirmation(self):
        execute_distribution(self.no)
        with self.assertRaises(ValidationError):
            self.send()
        with self.assertRaises(CommandError):
            call_command("provider_distribution", "execute-transport", self.no)
        output = StringIO()
        call_command("provider_distribution", "query", self.no, stdout=output)
        self.assertEqual(json.loads(output.getvalue())["transport_status"], "not_started")
        self.assertNotIn("acctpayment/pay", self.calls)

    def test_other_worker_wins_between_balance_and_registration(self):
        self.split()
        # Interleave after leaving the SDK's process-global signed request guard.
        # Nesting a second SDK POST inside the first one is not a worker race.
        original = HuifuBalancePaymentGateway.platform_balance

        def interleaved(gateway, acct_id):
            proof = original(gateway, acct_id)
            with patch.object(HuifuBalancePaymentGateway, "platform_balance", original):
                self.assertTrue(self.send()[1])
            return proof

        with patch.object(HuifuBalancePaymentGateway, "platform_balance", interleaved):
            self.assertFalse(self.send()[1])
        self.assertEqual(self.calls.count("acctpayment/pay"), 1)
        self.assertEqual(query_distribution(self.no).status, "succeeded")

    def test_changed_order_during_balance_query_blocks_payment(self):
        self.split()

        def flag_review():
            self.order.fulfillment_review_required = True
            self.order.save()

        self.before_balance = flag_review
        with self.assertRaises(ValidationError):
            self.send()
        self.assertNotIn("acctpayment/pay", self.calls)

    def test_timeout_then_signed_success_releases_pool_without_resubmission(self):
        self.split()
        self.fail_submit = True
        self.send()
        self.pay_state = "P"
        record = query_distribution(self.no)
        self.assertEqual(record.status, "processing")
        self.assertFalse(record.funds_released)
        self.assertFalse(ProviderIncomeEntry.objects.exists())
        self.pay_state = "S"
        record = query_distribution(self.no)
        self.assertTrue(record.funds_released)
        self.assertFalse(ProviderIncomeWallet.objects.get().hold_reason)
        self.assertEqual(ProviderIncomeEntry.objects.get().amount, 7600)
        self.assertEqual(self.calls.count("acctpayment/pay"), 1)

    @override_settings(HUIFU_FINANCE_RECOVERY_ENABLED=True)
    def test_verified_failed_transport_only_releases_pool_after_dual_review(self):
        from financeops.recovery import action, create_case
        self.split()
        self.send()
        self.pay_state = "F"
        record = query_distribution(self.no)
        self.assertEqual(record.status, "failed")
        self.assertTrue(record.funding_pool.hold_reason)
        case = create_case(kind="pool", target_id=record.funding_pool_id, actor=self.customer, note="test")
        case = action(case.pk, actor=self.customer, revision=case.revision, action="submit",
                      note="test", resolution="resume", evidence_reference="TEST-ONLY")
        case = action(case.pk, actor=self.provider.user, revision=case.revision, action="approve",
                      note="test", evidence_reference="TEST-ONLY")
        self.assertEqual(case.status, "restored")
        self.assertFalse(self.send()[1])
        record.refresh_from_db()
        self.assertTrue(record.funds_released)
        self.assertEqual(record.status, "failed")
        self.assertFalse(record.funding_pool.hold_reason)
        self.assertFalse(ProviderIncomeEntry.objects.exists())
        self.assertEqual(self.calls.count("acctpayment/pay"), 1)

    def test_unknown_submission_query_only_and_nonzero_fee_holds_wallet(self):
        self.split()
        self.fail_submit = True
        record, created = self.send()
        self.assertTrue(created)
        self.assertEqual(record.status, "unknown")
        self.assertFalse(self.send()[1])
        self.fee = "0.01"
        record = query_distribution(self.no)
        self.assertTrue(record.evidence_conflict_code)
        self.assertTrue(record.funding_pool.hold_reason)
        self.assertTrue(ProviderIncomeWallet.objects.get().hold_reason)
        self.fee = "0.00"
        query_distribution(self.no)
        self.assertFalse(ProviderIncomeEntry.objects.exists())
        self.assertEqual(self.calls.count("acctpayment/pay"), 1)

    def test_shortfall_and_disabled_switch_never_submit(self):
        self.split()
        self.available = "19.99"
        with self.assertRaises(ValidationError):
            self.send()
        self.available = "20.00"
        with override_settings(HUIFU_PROVIDER_TRANSPORT_PAYMENT_ENABLED=False), self.assertRaises(ValidationError):
            self.send()
        self.assertNotIn("acctpayment/pay", self.calls)
        self.assertTrue(self.send()[1])
        self.assertFalse(ProviderIncomeEntry.objects.exists())

    def cancel_taxi(self):
        self.settlement.distribution_plan.revisions.all().delete()
        self.settlement.distribution_plan.delete()
        self.settlement.delete()
        self.order.refresh_from_db()
        self.order.status = "departed"
        self.order.customer_confirmed_at = None
        self.order.transport_mode = "ride_hailing"
        self.order.departed_at = self.now
        self.order.cancellation_policy = {"version": "test", "config": cancellations.DEFAULTS}
        self.order.save()
        preview = cancellations.preview(order_no=self.no, customer=self.customer)
        cancellations.cancel(order_no=self.no, customer=self.customer, token=preview["token"],
                             personal_reason_confirmed=True)
        refund = self.order.refund_orders.get()
        refund.gateway_merchant_id = fx.MERCHANT
        refund.req_date, refund.req_seq_id = "20261219", "CANCEL-REFUND"
        refund.gateway_last_query_status, refund.gateway_last_query_digest = "S", "a" * 64
        refund.save()
        _complete_provider_order_refund(refund.refund_no, gateway_refund_no="REFUND-HF", refunded_at=self.now)
        self.order.refresh_from_db()
        self.settlement = self.order.settlement
        self.unconfirmed = "19.93"

    def test_cancel_only_retained_transport_confirmed_to_platform(self):
        self.cancel_taxi()
        record = self.split()
        self.assertEqual(record.snapshot["receivers"], [{"huifu_id": fx.MERCHANT, "div_amt": "19.93"}])
        self.assertEqual(record.snapshot["refund_fee_amount"], 28)
        self.assertTrue(self.send()[1])
        self.assertEqual(query_distribution(self.no).status, "succeeded")
        self.assertEqual(ProviderIncomeEntry.objects.get().amount, 2000)

    def test_refunded_funds_must_match_signed_evidence(self):
        self.cancel_taxi()
        self.unconfirmed = "20.00"
        with self.assertRaises(DistributionUncertain):
            execute_distribution(self.no)
        self.assertNotIn("payment/delaytrans/confirm", self.calls)

    def test_wrong_refund_fee_cannot_authorize_even_if_funds_match(self):
        self.cancel_taxi()
        self.refund_fee = "0.35"
        self.unconfirmed = "20.00"
        with self.assertRaises(DistributionUncertain):
            execute_distribution(self.no)
        self.assertNotIn("payment/delaytrans/confirm", self.calls)

    def test_cancellation_without_verified_refund_is_blocked(self):
        self.cancel_taxi()
        self.order.refund_orders.update(gateway_last_query_status="P")
        with self.assertRaises(ValidationError):
            execute_distribution(self.no)
        self.assertEqual(self.calls, [])

    def test_old_orders_keep_original_routing(self):
        with override_settings(HUIFU_PROVIDER_TRANSPORT_PAYMENT_ENABLED=False):
            self.payment.distribution_cohort = payment_cohort(
                self.order, self.allocation, self.config, now=self.now,
            )
            self.payment.save()
        record, _ = execute_distribution(self.no)
        self.assertEqual(record.snapshot["receivers"], fx.receivers(fx.USER_ID, fx.MERCHANT, 7600, 2365))
        self.assertNotIn("transport_amount", record.snapshot)
        self.assertEqual(query_distribution(self.no).status, "succeeded")
        self.assertEqual(ProviderIncomeEntry.objects.get().amount, 7600)

import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.gis.db import models
from django.db.models import Q

from providers.models import ProviderProfile, ProviderService


class ProviderOrder(models.Model):
    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "待支付"
        PENDING_ACCEPTANCE = "pending_acceptance", "待接单"
        PENDING_SUPPORT = "pending_support", "待客服处理"
        PENDING_SERVICE = "pending_service", "待服务"
        DEPARTED = "departed", "已出发"
        IN_SERVICE = "in_service", "服务中"
        PENDING_CONFIRMATION = "pending_confirmation", "待确认"
        PENDING_REVIEW = "pending_review", "待评价"
        COMPLETED = "completed", "已完成"
        TERMINATED = "terminated", "已提前终止"
        CANCELLED = "cancelled", "已取消"
        AFTER_SALES = "after_sales", "售后中"
        REFUNDED = "refunded", "已退款"

    class BillingType(models.TextChoices):
        HOURLY = "hourly", "按小时"
        PER_SESSION = "per_session", "按次"

    class ContactGender(models.TextChoices):
        MR = "mr", "先生"
        MS = "ms", "女士"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    order_no = models.CharField("订单号", max_length=32, unique=True)
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="provider_orders"
    )
    provider = models.ForeignKey(
        ProviderProfile, on_delete=models.PROTECT, related_name="orders"
    )
    service = models.ForeignKey(ProviderService, on_delete=models.PROTECT, related_name="orders")
    renewal_of = models.ForeignKey(
        "self", on_delete=models.PROTECT, related_name="renewals", null=True, blank=True
    )
    renewal_travel_until = models.DateTimeField(null=True, blank=True)
    provider_name_snapshot = models.CharField("达人名称快照", max_length=30)
    service_name_snapshot = models.CharField("服务名称快照", max_length=30)
    billing_type_snapshot = models.CharField(
        "计费方式快照", max_length=16, choices=BillingType
    )
    unit_price_amount = models.PositiveBigIntegerField("单价快照（分）")
    starts_at = models.DateTimeField("服务开始时间")
    ends_at = models.DateTimeField("服务结束时间")
    duration_minutes = models.PositiveIntegerField("服务时长（分钟）")
    map_source = models.CharField("地图来源", max_length=16, default="amap")
    meeting_location_name = models.CharField(
        "集合地点名称快照", max_length=100, blank=True, default=""
    )
    meeting_address = models.CharField("集合地点", max_length=255)
    source_longitude = models.DecimalField(
        "原始GCJ-02经度", max_digits=10, decimal_places=7, null=True, blank=True
    )
    source_latitude = models.DecimalField(
        "原始GCJ-02纬度", max_digits=10, decimal_places=7, null=True, blank=True
    )
    route_distance_km = models.DecimalField(
        "单程路线距离（公里）", max_digits=7, decimal_places=2, null=True, blank=True
    )
    contact_name = models.CharField("联系人", max_length=30)
    contact_gender = models.CharField(
        "联系人称谓", max_length=8, choices=ContactGender, blank=True, default=""
    )
    contact_phone = models.CharField("联系电话", max_length=20)
    note = models.CharField("备注", max_length=500, blank=True)
    service_fee_amount = models.PositiveBigIntegerField("服务费（分）")
    transport_fee_amount = models.PositiveBigIntegerField("往返交通费（分）", default=0)
    other_fee_amount = models.PositiveBigIntegerField("其他费用（分）", default=0)
    discount_amount = models.PositiveBigIntegerField("优惠金额（分）", default=0)
    payable_amount = models.PositiveBigIntegerField("应付金额（分）")
    pricing_snapshot = models.JSONField("计价规则快照", default=dict)
    transport_mode = models.CharField("下单出行方式", max_length=16, blank=True, default="")
    cancellation_policy = models.JSONField("下单取消规则及同意记录", default=dict, blank=True)
    cancellation_record = models.JSONField("取消费用裁定快照", default=dict, blank=True)
    arrived_at = models.DateTimeField("首次有效到场时间", null=True, blank=True)
    arrival_confirmation = models.JSONField("首次到场证据快照", default=dict, blank=True)
    provider_last_contact_at = models.DateTimeField("最近发起联系时间", null=True, blank=True)
    customer_wait_deadline_at = models.DateTimeField("用户失联等待截止", null=True, blank=True, db_index=True)
    customer_wait = models.JSONField("失联等待记录", default=dict, blank=True)
    status = models.CharField(
        "订单状态", max_length=24, choices=Status, default=Status.PENDING_PAYMENT
    )
    payment_expires_at = models.DateTimeField("支付及档期锁定截止时间")
    paid_at = models.DateTimeField("支付时间", null=True, blank=True)
    acceptance_expires_at = models.DateTimeField("达人接单截止时间", null=True, blank=True)
    accepted_at = models.DateTimeField("达人接单时间", null=True, blank=True)
    # Nullable deadlines deliberately leave pre-rollout orders out of automatic penalties.
    departure_deadline_at = models.DateTimeField("未出发自动取消截止时间", null=True, blank=True)
    start_deadline_at = models.DateTimeField("未开始服务核查时间", null=True, blank=True)
    completion_deadline_at = models.DateTimeField("未提交完成核查时间", null=True, blank=True)
    departure_timed_out_at = models.DateTimeField("未出发超时取消时间", null=True, blank=True)
    timeout_credit_points = models.PositiveSmallIntegerField("超时实际扣分", default=0)
    timeout_credit_reversed_at = models.DateTimeField("超时扣分申诉撤销时间", null=True, blank=True)
    provider_rejected_at = models.DateTimeField("达人拒单时间", null=True, blank=True)
    provider_rejection_reason = models.CharField("达人拒单原因", max_length=200, blank=True)
    support_contact_deadline_at = models.DateTimeField(
        "客服有效联系截止时间", null=True, blank=True
    )
    support_contacted_at = models.DateTimeField("客服有效联系时间", null=True, blank=True)
    support_contacted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="contacted_provider_orders",
        null=True,
        blank=True,
        verbose_name="有效联系登记人",
    )
    departed_at = models.DateTimeField("达人出发时间", null=True, blank=True)
    provider_contact_initiated_at = models.DateTimeField("达人发起联系时间", null=True, blank=True)
    departure_contact_confirmed_at = models.DateTimeField("达人确认已联系核实时间", null=True, blank=True)
    arrival_photo = models.OneToOneField(
        "mediafiles.MediaAsset",
        on_delete=models.PROTECT,
        related_name="provider_order_arrival_evidence",
        null=True,
        blank=True,
        limit_choices_to={"category": "order_evidence"},
        verbose_name="集合地点照片",
    )
    arrival_photo_uploaded_at = models.DateTimeField("集合照绑定时间", null=True, blank=True)
    arrival_longitude = models.DecimalField(
        "集合照GCJ-02经度", max_digits=10, decimal_places=7, null=True, blank=True
    )
    arrival_latitude = models.DecimalField(
        "集合照GCJ-02纬度", max_digits=10, decimal_places=7, null=True, blank=True
    )
    arrival_location_accuracy_m = models.DecimalField(
        "集合照定位精度（米）", max_digits=8, decimal_places=2, null=True, blank=True
    )
    service_started_at = models.DateTimeField("服务开始时间", null=True, blank=True)
    completion_submitted_at = models.DateTimeField("达人提交完成时间", null=True, blank=True)
    completion_longitude = models.DecimalField("完成GCJ-02经度", max_digits=10, decimal_places=7, null=True, blank=True)
    completion_latitude = models.DecimalField("完成GCJ-02纬度", max_digits=10, decimal_places=7, null=True, blank=True)
    completion_location_accuracy_m = models.DecimalField("完成定位精度（米）", max_digits=8, decimal_places=2, null=True, blank=True)
    fulfillment_policy = models.JSONField("履约时间规则快照", default=dict, blank=True)
    fulfillment_review_required = models.BooleanField("履约异常待审核", default=False, db_index=True)
    fulfillment_revision = models.PositiveIntegerField("履约异常版本", default=0)
    fulfillment_issues = models.JSONField("履约异常记录", default=list, blank=True)
    fulfillment_reviews = models.JSONField("履约复核记录", default=list, blank=True)
    confirmation_remaining_seconds = models.PositiveIntegerField("暂停时剩余确认秒数", null=True, blank=True)
    confirmation_expires_at = models.DateTimeField("用户确认截止时间", null=True, blank=True)
    customer_confirmed_at = models.DateTimeField("用户确认完成时间", null=True, blank=True)
    auto_confirmed_at = models.DateTimeField("系统自动确认时间", null=True, blank=True)
    review_expires_at = models.DateTimeField("评价截止时间", null=True, blank=True)
    cancelled_at = models.DateTimeField("取消时间", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_order"
        indexes = [
            models.Index(fields=("customer", "status", "-created_at")),
            models.Index(fields=("provider", "starts_at", "ends_at")),
            models.Index(fields=("status", "payment_expires_at")),
            models.Index(fields=("status", "confirmation_expires_at")),
            models.Index(fields=("status", "departure_deadline_at"), name="order_departure_deadline_idx"),
            models.Index(
                fields=("status", "support_contact_deadline_at"),
                name="provider_order_support_due_idx",
            ),
            models.Index(fields=("created_at",), name="provider_order_created_idx"),
            models.Index(
                fields=("paid_at",),
                condition=Q(paid_at__isnull=False),
                name="provider_order_paid_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=models.F("starts_at")), name="order_end_after_start"),
            models.CheckConstraint(condition=Q(payable_amount__gte=0), name="order_payable_nonnegative"),
            models.CheckConstraint(
                condition=Q(contact_gender__in=("", "mr", "ms")),
                name="provider_order_contact_gender_valid",
            ),
        ]
        ordering = ("-created_at",)
        verbose_name = "达人订单"
        verbose_name_plural = verbose_name

    def __str__(self):
        return self.order_no


def generate_provider_payment_no():
    return f"POP{uuid.uuid4().hex[:20].upper()}"


class CouponTemplate(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField("优惠券名称", max_length=80)
    description = models.CharField("使用说明", max_length=255, blank=True, default="")
    face_amount = models.PositiveIntegerField("面额（分）")
    min_order_amount = models.PositiveIntegerField("订单使用门槛（分）", default=0)
    valid_days = models.PositiveSmallIntegerField("领取后有效天数", default=30)
    is_active = models.BooleanField("是否启用", default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="created_coupon_templates",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="updated_coupon_templates",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "coupon_template"
        ordering = ("-created_at", "-id")


class UserCoupon(models.Model):
    name_snapshot = models.CharField(max_length=80, blank=True)
    issue_request_id = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    class Status(models.TextChoices):
        AVAILABLE = "available", "可使用"
        RESERVED = "reserved", "订单占用中"
        USED = "used", "已使用"
        REVOKED = "revoked", "已撤销"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    template = models.ForeignKey(
        CouponTemplate, on_delete=models.PROTECT, null=True, blank=True,
        related_name="coupons",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="coupons"
    )
    face_amount = models.PositiveIntegerField("面额（分）")
    min_order_amount = models.PositiveIntegerField("订单使用门槛（分）")
    expires_at = models.DateTimeField("过期时间")
    status = models.CharField(max_length=12, choices=Status, default=Status.AVAILABLE)
    reserved_order = models.OneToOneField(
        ProviderOrder, on_delete=models.PROTECT, null=True, blank=True,
        related_name="reserved_coupon",
    )
    used_at = models.DateTimeField(null=True, blank=True)
    source = models.CharField(max_length=24, default="manual")
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="issued_coupons",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="revoked_coupons",
    )
    revoke_reason = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "user_coupon"
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=("owner", "status", "expires_at"))]


class CouponCampaign(models.Model):
    """Operator-configured, explicitly claimed offers; not group activities."""

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=80)
    banner = models.ForeignKey("mediafiles.MediaAsset", on_delete=models.PROTECT, related_name="coupon_campaigns")
    template = models.ForeignKey(CouponTemplate, on_delete=models.PROTECT, related_name="claim_campaigns")
    template_snapshot = models.JSONField(default=dict, blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    stock = models.PositiveIntegerField()
    issued_count = models.PositiveIntegerField(default=0)
    sort_order = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, choices=(("draft", "草稿"), ("published", "已上架"), ("offline", "已下架")), default="draft")
    revision = models.PositiveIntegerField(default=1)
    published_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_coupon_campaigns")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="updated_coupon_campaigns")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "coupon_claim_campaign"
        ordering = ("sort_order", "-id")
        constraints = [
            models.CheckConstraint(condition=models.Q(stock__gte=models.F("issued_count")), name="claim_campaign_stock_gte_issued"),
            models.CheckConstraint(condition=models.Q(stock__gt=0), name="claim_campaign_positive_stock"),
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F("starts_at")), name="claim_campaign_valid_window"),
        ]
        indexes = [models.Index(fields=("status", "ends_at"), name="claim_campaign_public_idx")]


class CouponCampaignClaim(models.Model):
    campaign = models.ForeignKey(CouponCampaign, on_delete=models.PROTECT, related_name="claims")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="coupon_campaign_claims")
    coupon = models.OneToOneField(UserCoupon, on_delete=models.PROTECT, related_name="campaign_claim")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "coupon_campaign_claim"
        constraints = [models.UniqueConstraint(fields=("campaign", "user"), name="unique_campaign_claim_user")]


class CouponIssueBatch(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    request_id = models.UUIDField(unique=True, editable=False)
    template = models.ForeignKey(CouponTemplate, on_delete=models.PROTECT, related_name="issue_batches")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    template_snapshot = models.JSONField(default=dict)
    status = models.CharField(max_length=16, default="preview", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "coupon_issue_batch"
        ordering = ("-id",)


class CouponIssueRecipient(models.Model):
    batch = models.ForeignKey(CouponIssueBatch, on_delete=models.CASCADE, related_name="recipients")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=16, default="pending")
    coupon = models.OneToOneField(UserCoupon, on_delete=models.PROTECT, null=True, blank=True)
    error = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "coupon_issue_recipient"
        constraints = [models.UniqueConstraint(fields=("batch", "user"), name="unique_coupon_batch_user")]
        indexes = [models.Index(fields=("batch", "status", "id"), name="coupon_batch_pending_idx")]


class ProviderOrderPaymentOrder(models.Model):
    class Channel(models.TextChoices):
        UNSELECTED = "unselected", "待选择"
        BALANCE = "balance", "余额支付"
        MIXED = "mixed", "余额组合支付"
        MOCK_WECHAT = "mock_wechat", "模拟微信支付"
        MOCK_ALIPAY = "mock_alipay", "模拟支付宝"
        WECHAT = "wechat", "微信支付"
        ALIPAY = "alipay", "支付宝"

    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "待支付"
        PAID = "paid", "已支付"
        CLOSED = "closed", "已关闭"
        PARTIALLY_REFUNDED = "partially_refunded", "部分退款"
        REFUNDED = "refunded", "已退款"

    class PreorderStatus(models.TextChoices):
        NOT_STARTED = "not_started", "未发起"
        SUBMITTING = "submitting", "预下单处理中"
        READY = "ready", "预下单成功"
        FAILED = "failed", "预下单失败"

    payment_no = models.CharField(
        "支付单号",
        max_length=24,
        unique=True,
        default=generate_provider_payment_no,
        editable=False,
    )
    order = models.OneToOneField(
        ProviderOrder,
        on_delete=models.PROTECT,
        related_name="payment_order",
        verbose_name="达人订单",
    )
    payer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="provider_order_payment_orders",
        verbose_name="付款人",
    )
    service_fee_amount = models.PositiveBigIntegerField("服务费（分）")
    transport_fee_amount = models.PositiveBigIntegerField("交通费（分）")
    other_fee_amount = models.PositiveBigIntegerField("其他费用（分）")
    discount_amount = models.PositiveBigIntegerField("优惠金额（分）")
    payable_amount = models.PositiveBigIntegerField("应付金额（分）")
    pricing_snapshot = models.JSONField("计价规则快照", default=dict)
    channel = models.CharField(
        "支付渠道",
        max_length=20,
        choices=Channel,
        default=Channel.UNSELECTED,
    )
    status = models.CharField(
        "支付状态",
        max_length=24,
        choices=Status,
        default=Status.PENDING_PAYMENT,
    )
    gateway_trade_no = models.CharField("渠道交易号", max_length=128, blank=True)
    preorder_status = models.CharField(
        "汇付预下单状态",
        max_length=16,
        choices=PreorderStatus,
        default=PreorderStatus.NOT_STARTED,
    )
    gateway_merchant_id = models.CharField("汇付商户号", max_length=32, blank=True)
    req_date = models.CharField("汇付请求日期", max_length=8, blank=True)
    req_seq_id = models.CharField("汇付请求流水号", max_length=128, blank=True)
    payment_scene = models.CharField("支付场景", max_length=32, blank=True)
    delay_acct_flag = models.CharField("延时交易标记", max_length=1, default="N")
    distribution_cohort = models.JSONField("首次下单分账范围快照", default=dict)
    trade_type = models.CharField("汇付交易类型", max_length=16, blank=True)
    payment_invoke_payload = models.JSONField("客户端调起参数", default=dict, blank=True)
    wechat_payer_digest = models.CharField("付款微信摘要", max_length=64, blank=True)
    gateway_party_order_id = models.CharField("渠道商户订单号", max_length=64, blank=True)
    gateway_out_trans_id = models.CharField("渠道交易订单号", max_length=64, blank=True)
    gateway_response_code = models.CharField("汇付响应码", max_length=32, blank=True)
    gateway_response_digest = models.CharField("汇付响应摘要", max_length=64, blank=True)
    gateway_last_query_status = models.CharField("最近查单状态", max_length=8, blank=True)
    gateway_last_query_digest = models.CharField("最近查单响应摘要", max_length=64, blank=True)
    gateway_last_queried_at = models.DateTimeField("最近查单时间", null=True, blank=True)
    close_req_date = models.CharField("汇付关单请求日期", max_length=8, blank=True)
    close_req_seq_id = models.CharField("汇付关单请求流水号", max_length=128, blank=True)
    close_query_req_date = models.CharField("汇付关单查询日期", max_length=8, blank=True)
    close_query_req_seq_id = models.CharField(
        "汇付关单查询流水号", max_length=128, blank=True
    )
    gateway_close_status = models.CharField("汇付关单状态", max_length=8, blank=True)
    gateway_close_response_code = models.CharField(
        "汇付关单响应码", max_length=32, blank=True
    )
    gateway_close_response_digest = models.CharField(
        "汇付关单响应摘要", max_length=64, blank=True
    )
    gateway_close_queried_at = models.DateTimeField(
        "最近关单查询时间", null=True, blank=True
    )
    preorder_attempts = models.PositiveSmallIntegerField("预下单尝试次数", default=0)
    preorder_requested_at = models.DateTimeField("预下单请求时间", null=True, blank=True)
    preorder_ready_at = models.DateTimeField("预下单完成时间", null=True, blank=True)
    expires_at = models.DateTimeField("支付失效时间")
    paid_at = models.DateTimeField("支付时间", null=True, blank=True)
    closed_at = models.DateTimeField("关闭时间", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_order_payment_order"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(
                fields=("payer", "status", "-created_at"),
                name="provider_pay_payer_status_idx",
            ),
            models.Index(
                fields=("status", "expires_at"),
                name="provider_pay_status_exp_idx",
            ),
            models.Index(
                fields=("preorder_status", "-updated_at"),
                name="provider_pay_preorder_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    payable_amount=(
                        models.F("service_fee_amount")
                        + models.F("transport_fee_amount")
                        + models.F("other_fee_amount")
                        - models.F("discount_amount")
                    )
                ),
                name="provider_payment_amount_matches",
            ),
            models.UniqueConstraint(
                fields=("gateway_trade_no",),
                condition=~Q(gateway_trade_no=""),
                name="uniq_provider_gateway_trade_no",
            ),
            models.UniqueConstraint(
                fields=("req_date", "req_seq_id"),
                condition=~Q(req_seq_id=""),
                name="uniq_provider_huifu_request",
            ),
            models.UniqueConstraint(
                fields=("close_req_date", "close_req_seq_id"),
                condition=~Q(close_req_seq_id=""),
                name="uniq_provider_huifu_close_request",
            ),
            models.UniqueConstraint(
                fields=("close_query_req_date", "close_query_req_seq_id"),
                condition=~Q(close_query_req_seq_id=""),
                name="uniq_provider_huifu_close_query",
            ),
        ]
        verbose_name = "达人订单支付单"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.payment_no} / {self.order.order_no}"


class HuifuPaymentNotification(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "已接收"
        PROCESSED = "processed", "已处理"

    event_key = models.CharField("事件幂等键", max_length=64, unique=True)
    payment_order = models.ForeignKey(
        ProviderOrderPaymentOrder,
        on_delete=models.PROTECT,
        related_name="huifu_notifications",
        verbose_name="支付单",
    )
    huifu_id = models.CharField("汇付商户号", max_length=32)
    req_date = models.CharField("原请求日期", max_length=8)
    req_seq_id = models.CharField("原请求流水号", max_length=128)
    hf_seq_id = models.CharField("汇付全局流水号", max_length=128, blank=True)
    trans_type = models.CharField("交易类型", max_length=16, blank=True)
    notify_type = models.CharField("通知类型", max_length=8, blank=True)
    trans_stat = models.CharField("交易状态", max_length=8)
    trans_amt = models.CharField("交易金额（元）", max_length=16, blank=True)
    payload_digest = models.CharField("通知报文摘要", max_length=64)
    signature_verified = models.BooleanField("验签通过", default=False)
    query_req_date = models.CharField("查单请求日期", max_length=8, blank=True)
    query_req_seq_id = models.CharField("查单定位流水号", max_length=128, blank=True)
    query_response_digest = models.CharField("查单响应摘要", max_length=64, blank=True)
    status = models.CharField(
        "处理状态",
        max_length=16,
        choices=Status,
        default=Status.RECEIVED,
    )
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "huifu_payment_notification"
        ordering = ("-received_at", "-id")
        indexes = [
            models.Index(fields=("req_date", "req_seq_id"), name="huifu_notify_request_idx"),
            models.Index(fields=("status", "-received_at"), name="huifu_notify_status_idx"),
        ]

    def __str__(self):
        return self.event_key


def generate_provider_refund_no():
    return f"POR{uuid.uuid4().hex[:20].upper()}"


class ProviderOrderRefundOrder(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "待退款"
        PROCESSING = "processing", "退款处理中"
        SUCCEEDED = "succeeded", "退款成功"
        FAILED = "failed", "退款失败"

    class SourceType(models.TextChoices):
        AFTER_SALES = "after_sales", "退款售后"
        ADMIN = "admin", "后台退款"
        SYSTEM = "system", "系统退款"

    refund_no = models.CharField(
        "退款单号",
        max_length=24,
        unique=True,
        default=generate_provider_refund_no,
        editable=False,
    )
    idempotency_key = models.CharField("幂等键", max_length=120, unique=True)
    order = models.ForeignKey(
        ProviderOrder,
        on_delete=models.PROTECT,
        related_name="refund_orders",
        verbose_name="达人订单",
    )
    payment_order = models.ForeignKey(
        ProviderOrderPaymentOrder,
        on_delete=models.PROTECT,
        related_name="refund_orders",
        verbose_name="原支付单",
    )
    beneficiary = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="provider_order_refund_orders",
        verbose_name="退款用户",
    )
    source_type = models.CharField("退款来源", max_length=20, choices=SourceType)
    source_reference = models.CharField("来源单号", max_length=64)
    service_fee_refund_amount = models.PositiveBigIntegerField("服务费退款（分）")
    transport_fee_refund_amount = models.PositiveBigIntegerField("交通费退款（分）")
    other_fee_refund_amount = models.PositiveBigIntegerField("其他费用退款（分）")
    refund_amount = models.PositiveBigIntegerField("退款总额（分）")
    wallet_refund_amount = models.PositiveBigIntegerField("余额退款（分）", default=0)
    external_refund_amount = models.PositiveBigIntegerField("外部渠道退款（分）", default=0)
    allocation_snapshot = models.JSONField("退款分配快照", default=dict)
    status = models.CharField(
        "退款状态", max_length=20, choices=Status, default=Status.PENDING
    )
    gateway_merchant_id = models.CharField("汇付商户号", max_length=32, blank=True)
    req_date = models.CharField("汇付退款请求日期", max_length=8, blank=True)
    req_seq_id = models.CharField("汇付退款请求流水号", max_length=128, blank=True)
    gateway_refund_no = models.CharField("渠道退款号", max_length=128, blank=True)
    gateway_status = models.CharField("渠道退款状态", max_length=8, blank=True)
    gateway_response_code = models.CharField("汇付响应码", max_length=32, blank=True)
    gateway_response_digest = models.CharField("汇付响应摘要", max_length=64, blank=True)
    gateway_last_query_status = models.CharField("最近退款查询状态", max_length=8, blank=True)
    gateway_last_query_digest = models.CharField(
        "最近退款查询响应摘要", max_length=64, blank=True
    )
    gateway_last_queried_at = models.DateTimeField(
        "最近退款查询时间", null=True, blank=True
    )
    reason = models.CharField("退款原因", max_length=1000)
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="operated_provider_order_refunds",
        null=True,
        blank=True,
        verbose_name="操作人",
    )
    requested_at = models.DateTimeField("申请时间", auto_now_add=True)
    refunded_at = models.DateTimeField("退款完成时间", null=True, blank=True)
    failure_reason = models.CharField("失败原因", max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_order_refund_order"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(
                fields=("order", "status", "-created_at"),
                name="provider_ref_order_status_idx",
            ),
            models.Index(
                fields=("status", "requested_at"),
                name="provider_ref_status_req_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    refund_amount=(
                        models.F("service_fee_refund_amount")
                        + models.F("transport_fee_refund_amount")
                        + models.F("other_fee_refund_amount")
                    )
                ),
                name="provider_refund_amount_matches",
            ),
            models.CheckConstraint(
                condition=Q(refund_amount__gt=0),
                name="provider_refund_amount_positive",
            ),
            models.CheckConstraint(
                condition=Q(
                    refund_amount=(
                        models.F("wallet_refund_amount")
                        + models.F("external_refund_amount")
                    )
                ),
                name="provider_refund_route_matches",
            ),
            models.UniqueConstraint(
                fields=("gateway_refund_no",),
                condition=~Q(gateway_refund_no=""),
                name="uniq_provider_gateway_refund_no",
            ),
            models.UniqueConstraint(
                fields=("req_date", "req_seq_id"),
                condition=~Q(req_seq_id=""),
                name="uniq_provider_huifu_refund_request",
            ),
        ]
        verbose_name = "达人订单退款单"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.refund_no} / {self.order.order_no}"

    def save(self, *args, **kwargs):
        if (
            self.refund_amount
            and not self.wallet_refund_amount
            and not self.external_refund_amount
        ):
            self.external_refund_amount = self.refund_amount
        return super().save(*args, **kwargs)


class HuifuRefundNotification(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "已接收"
        PROCESSED = "processed", "已处理"

    event_key = models.CharField("事件幂等键", max_length=64, unique=True)
    refund_order = models.ForeignKey(
        ProviderOrderRefundOrder,
        on_delete=models.PROTECT,
        related_name="huifu_notifications",
        verbose_name="退款单",
    )
    huifu_id = models.CharField("汇付商户号", max_length=32)
    req_date = models.CharField("退款请求日期", max_length=8)
    req_seq_id = models.CharField("退款请求流水号", max_length=128)
    hf_seq_id = models.CharField("汇付退款全局流水号", max_length=128, blank=True)
    trans_type = models.CharField("交易类型", max_length=32, blank=True)
    trans_stat = models.CharField("退款状态", max_length=8, blank=True)
    ord_amt = models.CharField("退款金额（元）", max_length=16, blank=True)
    payload_digest = models.CharField("通知报文摘要", max_length=64)
    signature_verified = models.BooleanField("验签通过", default=False)
    query_response_digest = models.CharField("退款查询响应摘要", max_length=64, blank=True)
    status = models.CharField(
        "处理状态", max_length=16, choices=Status, default=Status.RECEIVED
    )
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "huifu_refund_notification"
        ordering = ("-received_at", "-id")
        indexes = [
            models.Index(
                fields=("req_date", "req_seq_id"), name="huifu_ref_notify_req_idx"
            ),
            models.Index(
                fields=("status", "-received_at"), name="huifu_ref_notify_status_idx"
            ),
        ]

    def __str__(self):
        return self.event_key


def generate_provider_settlement_no():
    return f"POS{uuid.uuid4().hex[:20].upper()}"


class ProviderOrderSettlement(models.Model):
    class Status(models.TextChoices):
        RISK_FROZEN = "risk_frozen", "风险冻结中"
        DISPUTE_FROZEN = "dispute_frozen", "争议冻结中"
        SETTLED = "settled", "平台账务已结算"
        CANCELLED = "cancelled", "已取消"

    settlement_no = models.CharField(
        "结算单号",
        max_length=24,
        unique=True,
        default=generate_provider_settlement_no,
        editable=False,
    )
    order = models.OneToOneField(
        ProviderOrder,
        on_delete=models.PROTECT,
        related_name="settlement",
        verbose_name="达人订单",
    )
    provider = models.ForeignKey(
        ProviderProfile,
        on_delete=models.PROTECT,
        related_name="order_settlements",
        verbose_name="结算达人",
    )
    paid_amount = models.PositiveBigIntegerField("实付金额（分）")
    refunded_amount = models.PositiveBigIntegerField("已退款金额（分）", default=0)
    net_service_fee_amount = models.PositiveBigIntegerField("净服务费（分）")
    net_transport_fee_amount = models.PositiveBigIntegerField("净交通费（分）")
    net_other_fee_amount = models.PositiveBigIntegerField("净其他费用（分）")
    platform_commission_rate = models.DecimalField(
        "平台抽成比例（%）", max_digits=5, decimal_places=2, default=Decimal("20.00")
    )
    platform_commission_amount = models.PositiveBigIntegerField("平台抽成（分）")
    provider_service_income_amount = models.PositiveBigIntegerField("达人服务收入（分）")
    provider_settlement_amount = models.PositiveBigIntegerField("达人结算金额（分）")
    status = models.CharField(
        "结算状态", max_length=24, choices=Status, default=Status.RISK_FROZEN
    )
    frozen_at = models.DateTimeField("冻结开始时间")
    freeze_until = models.DateTimeField("冻结截止时间")
    dispute_reason = models.CharField("争议冻结原因", max_length=1000, blank=True)
    calculation_snapshot = models.JSONField("结算计算快照", default=dict)
    settled_at = models.DateTimeField("平台账务结算时间", null=True, blank=True)
    cancelled_at = models.DateTimeField("取消时间", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_order_settlement"
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(
                fields=("status", "freeze_until"),
                name="provider_set_status_freeze_idx",
            ),
            models.Index(
                fields=("provider", "status", "-created_at"),
                name="provider_set_owner_status_idx",
            ),
            models.Index(
                fields=("provider", "status", "frozen_at"),
                name="provider_set_turnover_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(refunded_amount__lte=models.F("paid_amount")),
                name="provider_set_refunded_lte_paid",
            ),
            models.CheckConstraint(
                condition=Q(
                    provider_settlement_amount=(
                        models.F("provider_service_income_amount")
                        + models.F("net_transport_fee_amount")
                        + models.F("net_other_fee_amount")
                    )
                ),
                name="provider_settlement_amount_matches",
            ),
            models.CheckConstraint(
                condition=Q(
                    paid_amount=(
                        models.F("refunded_amount")
                        + models.F("platform_commission_amount")
                        + models.F("provider_settlement_amount")
                    )
                ),
                name="provider_settlement_balance_matches",
            ),
            models.CheckConstraint(
                condition=Q(freeze_until__gte=models.F("frozen_at")),
                name="provider_settlement_freeze_valid",
            ),
        ]
        verbose_name = "达人订单结算单"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.settlement_no} / {self.order.order_no}"


def generate_provider_settlement_plan_no():
    return f"PSP{uuid.uuid4().hex[:20].upper()}"


class ProviderOrderSettlementPlan(models.Model):
    """Local preparation only. None of these states means funds were transferred."""

    class Status(models.TextChoices):
        WAITING = "waiting", "等待结算条件"
        READY = "ready", "业务条件已满足"
        BLOCKED = "blocked", "待接通或核实资金链路"
        CANCELLED = "cancelled", "无需分账"

    class FundingType(models.TextChoices):
        UNKNOWN = "unknown", "资金来源待核实"
        EXTERNAL = "external", "全额外部支付"
        WALLET = "wallet", "余额支付"
        MIXED = "mixed", "混合支付"

    plan_no = models.CharField(
        max_length=24, unique=True, default=generate_provider_settlement_plan_no,
        editable=False, verbose_name="分账准备单号",
    )
    settlement = models.OneToOneField(
        ProviderOrderSettlement, on_delete=models.PROTECT, related_name="distribution_plan",
    )
    status = models.CharField(max_length=24, choices=Status, default=Status.BLOCKED)
    funding_type = models.CharField(
        max_length=16, choices=FundingType, default=FundingType.UNKNOWN,
    )
    paid_amount = models.PositiveBigIntegerField("订单实付（分）")
    refunded_amount = models.PositiveBigIntegerField("已退款（分）")
    provider_amount = models.PositiveBigIntegerField("达人应结算（分）")
    platform_amount = models.PositiveBigIntegerField("平台抽成（分）")
    funding_snapshot = models.JSONField("支付来源核对快照", default=dict)
    fee_policy_snapshot = models.JSONField("平台手续费承担规则快照", default=dict)
    blockers = models.JSONField("未出款原因", default=list)
    requires_manual_review = models.BooleanField("历史结算需人工核账", default=True)
    revision = models.PositiveIntegerField(default=1)
    evaluated_at = models.DateTimeField("最近核对时间")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_order_settlement_plan"
        constraints = [
            models.CheckConstraint(
                condition=Q(paid_amount=(
                    models.F("refunded_amount") + models.F("provider_amount")
                    + models.F("platform_amount")
                )),
                name="provider_plan_amount_matches",
            ),
        ]


class ProviderOrderSettlementPlanRevision(models.Model):
    """Append-only application audit: retries with identical values add no revision."""

    plan = models.ForeignKey(
        ProviderOrderSettlementPlan, on_delete=models.PROTECT, related_name="revisions",
    )
    revision = models.PositiveIntegerField()
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "provider_order_settlement_plan_revision"
        ordering = ("revision",)
        constraints = [models.UniqueConstraint(
            fields=("plan", "revision"), name="uniq_provider_plan_revision",
        )]


class ProviderOrderDistributionPreflight(models.Model):
    """Latest channel-execution gate; independent of local settlement readiness."""

    class Status(models.TextChoices):
        DEFERRED = "deferred", "渠道预检查未通过"
        BLOCKED = "blocked", "暂停自动分账，待人工核账"
        REGISTERED = "registered", "已登记分账请求"

    settlement = models.OneToOneField(
        ProviderOrderSettlement, on_delete=models.PROTECT, related_name="distribution_preflight",
    )
    status = models.CharField(max_length=16, choices=Status)
    reason_code = models.CharField(max_length=64, blank=True)
    reason_message = models.CharField(max_length=200, blank=True)
    failure_count = models.PositiveIntegerField(default=0)
    checked_at = models.DateTimeField()
    next_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = "provider_distribution_preflight"


class ProviderBalancePaymentPool(models.Model):
    """Serialize platform account payments; no balance is invented locally.

    Generation changes on reservation/release, invalidating in-flight balance
    queries. A signed failure/conflict holds the pool for manual reconciliation.
    """

    scope = models.CharField(max_length=64, unique=True)
    generation = models.PositiveBigIntegerField(default=0)
    hold_reason = models.CharField(max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_balance_payment_pool"


class ProviderOrderDistribution(models.Model):
    """One settlement, with at most one additional, separately identified fare payment.

    No retry creates a second request, even after a failure. Reversal/re-distribution
    is intentionally outside this controlled pilot and requires reconciliation.
    """

    class Status(models.TextChoices):
        SUBMITTING = "submitting", "分账请求已登记"
        UNKNOWN = "unknown", "分账结果待核实"
        PROCESSING = "processing", "渠道分账处理中"
        SUCCEEDED = "succeeded", "渠道分账成功（非银行卡到账）"
        FAILED = "failed", "渠道分账失败（禁止自动重发）"

    class Route(models.TextChoices):
        DELAYED = "delayed", "原支付延时分账"
        BALANCE = "balance", "平台余额支付结算"

    settlement = models.OneToOneField(ProviderOrderSettlement, on_delete=models.PROTECT, related_name="distribution")
    route = models.CharField(max_length=16, choices=Route, default=Route.DELAYED)
    req_date = models.CharField(max_length=8)
    req_seq_id = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=16, choices=Status, default=Status.SUBMITTING)
    snapshot = models.JSONField("不可变分账请求快照")
    split_status = models.CharField(max_length=16, blank=True, choices=Status)
    payment_fee_amount = models.PositiveBigIntegerField("支付手续费（分）", null=True)
    split_fee_amount = models.PositiveBigIntegerField("分账手续费（分）", null=True)
    account_payment_fee_amount = models.PositiveBigIntegerField("余额支付手续费（分）", null=True)
    funding_pool = models.ForeignKey(
        ProviderBalancePaymentPool, on_delete=models.PROTECT, null=True, related_name="payments",
    )
    funds_reserved_amount = models.PositiveBigIntegerField("本次付款及费用预留（分）", null=True)
    funds_released = models.BooleanField(default=False)
    failure_reviewed_at = models.DateTimeField(null=True, editable=False)
    gateway_trade_no = models.CharField(max_length=128, blank=True)
    response_code = models.CharField(max_length=8, blank=True)
    response_digest = models.CharField(max_length=64, blank=True)
    attention_reason = models.CharField(max_length=200, blank=True)
    evidence_conflict_code = models.CharField(max_length=64, blank=True)
    last_queried_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_order_distribution"
        constraints = [
            models.UniqueConstraint(
                fields=("funding_pool",),
                condition=models.Q(funding_pool__isnull=False, funds_released=False),
                name="one_pending_provider_balance_payment_per_pool",
            ),
        ]

    @property
    def channel_status_label(self):
        if self.split_status == self.Status.SUCCEEDED:
            return {
                "submitting": "延时确认成功，交通费付款已登记",
                "processing": "延时确认成功，交通费待结清",
                "unknown": "交通费付款结果待核实",
                "succeeded": "分账与交通费均已到账（非银行卡到账）",
                "failed": "交通费付款失败（待人工核账）",
            }[self.status]
        if self.route == self.Route.BALANCE:
            return {
                "submitting": "余额付款请求已登记",
                "unknown": "余额付款结果待核实",
                "processing": "余额付款处理中",
                "succeeded": "达人账户收款成功（非银行卡到账）",
                "failed": "余额付款失败（待人工核账）",
            }[self.status]
        return self.get_status_display()


class ProviderTransportPayment(models.Model):
    """One immutable payment intent registered after the delayed confirmation."""

    distribution = models.OneToOneField(
        ProviderOrderDistribution, on_delete=models.PROTECT, related_name="transport_payment",
    )
    req_date = models.CharField(max_length=8)
    req_seq_id = models.CharField(max_length=32, unique=True)
    snapshot = models.JSONField()
    status = models.CharField(max_length=16, choices=ProviderOrderDistribution.Status, default="submitting")
    gateway_trade_no = models.CharField(max_length=128, blank=True)
    response_code = models.CharField(max_length=8, blank=True)
    response_digest = models.CharField(max_length=64, blank=True)
    succeeded_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class ProviderOrderDistributionObservation(models.Model):
    """Append-only sanitized evidence; no raw signed payloads or personal data."""
    distribution = models.ForeignKey(ProviderOrderDistribution, on_delete=models.PROTECT, related_name="observations")
    kind = models.CharField(max_length=8)
    status = models.CharField(max_length=16)
    response_code = models.CharField(max_length=8, blank=True)
    response_digest = models.CharField(max_length=64, blank=True)
    reason_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "provider_distribution_observation"


class ProviderOrderReview(models.Model):
    class AuditStatus(models.TextChoices):
        PENDING = "pending", "待审核"
        APPROVED = "approved", "审核通过"
        REJECTED = "rejected", "审核驳回"

    order = models.OneToOneField(
        ProviderOrder,
        on_delete=models.PROTECT,
        related_name="review",
        verbose_name="达人订单",
    )
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="provider_order_reviews",
        verbose_name="评价用户",
    )
    provider = models.ForeignKey(
        ProviderProfile,
        on_delete=models.PROTECT,
        related_name="order_reviews",
        verbose_name="达人",
    )
    rating = models.PositiveSmallIntegerField("评分")
    content = models.CharField("评价内容", max_length=500, blank=True)
    images = models.ManyToManyField(
        "mediafiles.MediaAsset",
        related_name="provider_order_reviews",
        blank=True,
        verbose_name="评价图片",
    )
    is_anonymous = models.BooleanField("匿名评价", default=False)
    is_auto_generated = models.BooleanField("系统默认好评", default=False)
    is_visible = models.BooleanField("公开显示", default=True)
    audit_status = models.CharField(
        "审核状态", max_length=16, choices=AuditStatus, default=AuditStatus.PENDING
    )
    audit_rejection_reason = models.CharField("审核驳回原因", max_length=500, blank=True)
    audited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="audited_provider_order_reviews",
        null=True,
        blank=True,
        verbose_name="审核人",
    )
    audited_at = models.DateTimeField("审核时间", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "provider_order_review"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rating__gte=1) & models.Q(rating__lte=5),
                name="provider_review_rating_between_1_5",
            )
        ]
        indexes = [
            models.Index(fields=("provider", "is_visible", "-created_at")),
            models.Index(fields=("audit_status", "-created_at")),
        ]
        verbose_name = "达人订单评价"
        verbose_name_plural = verbose_name

    def __str__(self):
        return f"{self.order.order_no} / {self.rating}星"

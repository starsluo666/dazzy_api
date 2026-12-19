# 外部支付订单的交通费结算

适用于 DAZZY 的 Django 聚合支付、延时确认和汇付账户余额支付。用户按订单总额支付一次，后端按结算单分别登记延时确认和交通费余额付款。全额钱包和组合支付保留原有结算路径。

## 适用条件

业务方已向汇付确认本商户开通 Pro，基本户入账后可立即用于交通费付款，交通费余额付款免手续费，不计入原交易分账比例限制，取消后仅留交通费的场景也适用。这些是本项目的商户条件，公开文档没有承诺所有商户都具备相同权限。本地测试不核实签约配置。

- 只处理启用后创建支付请求、写入 `distribution_cohort.transport=balance-v1` 且支付时间不早于配置起点的全额外部延时交易。未标记订单维持原路由。不得手工改历史快照或补发旧流水。
- 正常履约沿用原结算冻结期、售后、优惠和佣金快照。交通费取优惠后净额，其他费用照原规则随服务分账，达人应收总额不变。
- 取消只开放本人确认的出租车／网约车已出发未到达、仅保留交通费、存在一笔成功原路退款的场景。要求原支付、签名退款查单、资金来源和各项金额全部相符。退款查单缺少手续费、手续费与规则不符或待确认金额不符，均停止。到场违约金、空单费、提前终止、争议或人工售后保持原核账流程。
- 已登记渠道请求后继续禁止自动退款。已发生交通费付款的订单，财务必须分别核实延时确认、余额付款和消费者退款，不能仅按一个流水认定全部退回。此版本没有新增自动冲正或自动重付。

## 金额与状态

以分为单位。假设实付 10000，服务费 8000，车费 2000，平台抽成 30%，实收内扣手续费 35，其他费用为零。

| 场景 | 达人分账 | 平台确认金额 | 平台支付交通费 | 达人入账 |
| --- | ---: | ---: | ---: | ---: |
| 正常完成 | 5600 | 4365 | 2000 | 7600 |
| 出发后取消，退款 8000，已核实退费 28 | 0 | 1993 | 2000 | 2000 |

取消示例中平台从自有资金补足 7 分差额。实际入账以渠道证据为准。只有平台基本户可用余额足额，才会支付完整交通费。外扣订单不会再次从延时确认金额中扣手续费。

1. 交易确认使用 PD 流水。达人分账额为达人应收总额减净车费。平台确认金额包含车费，内扣时再扣除未退回的收款手续费。仅有车费时只传平台接收方。
2. 经签名查单确认第一笔成功后，才允许创建唯一的 PT 流水。使用已核实的同一平台基本户和原达人收款账户，共用余额付款资金池锁。先提交数据库事务，再请求汇付。同步响应仅用作观察记录。
3. 两笔查单都成功且金额、费用、身份一致，才按达人应收总额写一条收入流水。主状态是整体结算进度，`split_status` 与 `transport_status` 分别表示两笔进度。资金到达汇付账户后仍需另行提现。
4. 超时、查无记录或结果未知只查原流水。费用非零或收款人不符等证据冲突暂停出款并转人工核账。只有明确失败且无冲突的付款可走双人复核解除后续付款暂停，原单不重发。任一笔失败时原已成功的交易保留在对账记录中。

## 部署与验收

先应用 `orders/0041_transport_payment` 并更新 API、worker 和调度进程，保持新开关关闭。核对后台「资金上线检查」中的交通费余额支付项，生产配置不从测试样例复制。

| 配置 | 用途 |
| --- | --- |
| `HUIFU_PROVIDER_TRANSPORT_PAYMENT_ENABLED` | 独立开关，默认 false。控制新支付标记及交通费路径执行 |
| `HUIFU_PROVIDER_DELAYED_PAYMENT_ENABLED`、`HUIFU_PROVIDER_DISTRIBUTION_ENABLED`、`HUIFU_PROVIDER_INCOME_JOBS_ENABLED` | 新外部延时支付、确认执行、调度及原流水查询 |
| `HUIFU_PROVIDER_PLATFORM_FEE_POLICY_CONFIRMED`、`HUIFU_PROVIDER_BALANCE_PAYMENT_CONFIRMED` | 平台费用承担与余额付款权限确认 |
| `HUIFU_PROVIDER_DISTRIBUTION_MAX_CENTS`、`HUIFU_PROVIDER_BALANCE_PAYMENT_MAX_CENTS` | 平台内部单笔保护，分别覆盖外部支付金额与车费 |
| `HUIFU_PROVIDER_BALANCE_PAYMENT_ACCT_ID`、`HUIFU_PROVIDER_BALANCE_PAYMENT_START_AT` | 已核实的平台基本户和带时区的启用时间 |
| `HUIFU_PROVIDER_BALANCE_PAYMENT_FEE_MODE`、`HUIFU_PROVIDER_BALANCE_PAYMENT_TRANSFER_TYPE`、`HUIFU_PROVIDER_BALANCE_PAYMENT_RISK_IP` | 按商户签约配置、实际业务类型及风控来源设置 |

交通费路径不要求开启 `HUIFU_PROVIDER_BALANCE_PAYMENT_ENABLED`，该开关单独控制钱包和组合订单。车费付款预留手续费为零。关闭交通费开关不会将已标记订单改回全额分账。保留收入任务运行以查询已登记流水，核清在途款项后再调整配置。

本地无资金测试使用 `python scripts/check_wechat_auth.py orders.test_transport_payments`。生产核查可以用 `provider_distribution inspect <订单号>` 查看本地记录，或用 `provider_distribution query <订单号>` 查询已登记原流水并核对入账。查询不会发起付款。真实出款命令与查询分离，执行时需要明确的资金操作标志。

上线验收应单独核对正常完成、仅留车费、出款余额不足、未收到同步结果和次日交易／分账账单。核查微信只有一次收款，平台与达人账务、两笔渠道流水、手续费及可提现余额一致。

## 汇付依据

- [订单分账开发接入](https://paas.huifu.com/docs/bzb/#/zhzjfw/ddfz/ddfz_kfzy) 与 [交易确认查询](https://paas.huifu.com/open/doc/api/#/smzf/api_jyqrcx)
- [余额支付业务范围与计费](https://paas.huifu.com/docs/bzb/#/zhzjfw/yezf/yezf)、[余额支付](https://paas.huifu.com/open/doc/api/#/yuer/api_acctpayzf.md) 与 [余额支付查询](https://paas.huifu.com/open/doc/api/#/yuer/api_acctpaycx.md)
- [退款手续费规则](https://paas.huifu.com/open/doc/api/#/api_tksxfsm)、[交易确认退款](https://paas.huifu.com/open/doc/api/#/smzf/api_jyqrtk) 与 [余额支付退款](https://paas.huifu.com/open/doc/api/#/yuer/api_acctpaytk.md)

本次复用 huifu-pay-integration 的存量系统接入、Python 适配、聚合交易查询、退款查询及支付字段目录，渠道调用走 dg-sdk 和既有验签封装。

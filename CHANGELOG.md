# Changelog

## Unreleased — 种子源健康检查：瞬时失败退避重试 + 失败原因可诊断

- **瞬时失败重试**：`check_source` 对连接 / TLS / 超时 / HTTP 408·425·429·5xx
  按 `seed_check_retry_delay × 2^n` 退避重试（新增配置 `seed_check_retries`
  默认 2、`seed_check_retry_delay` 默认 2.0s）；404 等永久错误不重试。
  全部尝试失败才判 `dead`，重试后恢复标「重试 N 次后成功」——2026-12-27
  seed-health #81 两个 raw 源瞬时不可达导致整条日检 failure，单次抖动不再误报。
- **失败原因可诊断**：`_fetch_head` 之前把所有异常吞成「请求失败或超时」，
  现在 detail 带具体原因与尝试次数（如 `请求失败或超时（已试 3 次：HTTP 429）`、
  `请求失败或超时（HTTP 404）`），能区分上游改路径与网络抖动。
- **测试**：`tests/test_seed_health.py` 15 → 25（重试恢复 / 永久错误不重试 /
  退避序列 / 耗尽 / HTTP 分类），新增 `tests/test_check_seeds.py` 4 个 CLI
  入口测试（exit code 0/1、配置转发）；全量 **497 passed**。

## v2.5.0 — 离线 IP 画像（MMDB）+ EIV 受限子池淘汰 + 产出缩水告警

借鉴 [goip](https://github.com/hezhizheng/goip) 与
[ip2geo](https://github.com/haxqer/ip2geo)，把 `--ipinfo` 的画像后端从
「纯在线 ip-api.com（限速约 45 次/分钟、串行、国内可能不可达）」升级为
「离线 mmdb 优先 + 在线兜底」。

### 新增

- **`screener/geo.py`**：离线 MMDB 访问 + 字段归一化 + 下载更新（原子替换 +
  校验）。`normalize()` 输出与 ip-api 在线结果同构，score/output/main 来源无关。
- **离线优先 + 在线兜底**：`ipinfo.enrich()` 重写——mmdb 命中本地查（毫秒级、
  无限额、无缓存写），miss 回退 ip-api；本地缓存只存在线结果。
- **`--update-geo` / `--geo-db` / `--geo-force`**：下载/更新 `Merged-IP.mmdb`
  （Merged-IP-Data，免费无 key，含 ASN 三元组 + proxy 布尔族），带新鲜度守卫
  与 gh-proxy 国内镜像兜底；CI `auto-run.yml` 每次运行前自动更新并默认开启
  `--ipinfo`。
- **`country_name` / `continent` 内置回填**：数据源缺这两个字段时，用内置
  ISO 3166 表按 `country`（ISO 码）反查补全（零依赖）；`timezone` 无法反查、
  保持数据源原值。
- **`clean-ips.json` 画像瘦身**：`ipinfo` 只保留核心子集（`country`/`city`/
  `as`/`asn_org`/`hosting`/`cdn`/`proxy`/`anonymous`），完整画像按 IP 索引拆到
  `result/ipinfo.json`；`clean-ips.txt` 订阅行不变。体积：51KB（旧版无画像）→
  88KB（完整画像）→ 63KB（瘦身后），相对旧版净 **+22%**、相对完整版 -28%。
- **`probe_host` EIV 受限子池淘汰**（借鉴 self-hosted-best-cf-ip-scanner）：填自己
  的 CF 代理域名（裸域名）后，对每个候选再打一次该域名，403 且响应体含 `error 1034`
  （专属/静态/BYOIP 段，只在所属账号 zone 可用）即淘汰——避免把「物理最近但订阅者
  连不上」的假最快 IP 当优选放出去。判定精确优先：纯 403（不含 1034）不淘汰、记
  「不确定」并在订阅行备注标「域名403-未定」，连接/TLS 失败单独计数。留空 = 关闭
  （与旧行为一致）。
- **`shrink_alert_ratio` 产出缩水告警**：最终产出 < top_n × 该比例（默认 0.8，
  0 = 关闭）时打 `[warn]`，帮助区分「池子薄」还是「过滤严」（EIV 淘汰 / purity /
  速度门槛都可能压产出）。

### 行为变更（Breaking-ish）

- **`country` 在线路径由全名 → ISO 码**：离线(mmdb)与在线(ip-api)统一输出
  ISO 码（如 `US`），全名存 `country_name`；订阅行 `United States/San Jose`
  变为 `US/San Jose`。
- **`flags.vpn` / `flags.tor` 由恒 `None` → 真实值**：离线画像下由
  `proxy.is_vpn` / `proxy.is_tor` 填充；`tor` 开始触发既有 risk 扣分
  （-20，打分在选品后，不影响筛选）。
- **`network_type` 新增 `VPN` / `Tor出口` 两档**（优先级高于「机房/云」）。
- **txt 订阅备注撤掉 `network_type` 噪声档**：Merged-IP 下 hosting 稀疏时该字段
  落到「代理标记」档且随上游发布波动，对 CF 任播 IP 是噪声；`clean-ips.json`
  已裁掉它，txt 备注对齐（仍保留 country/city/ASN）。
- **`purity_filter` 承重墙警告**：Merged-IP 把 Cloudflare 全段标为 is_proxy=true，
  开启 purity_filter + reject_proxy 会把产出全灭（0 产出 + 空结果告警），config
  注释已写明勿开；`proxy` 字段来源注释由「ip-api 免费字段」更正为 mmdb。
- 新增依赖 `maxminddb>=2.0`（纯 Python，懒加载，缺失则降级纯在线）。

### 兼容

- 不加 `--ipinfo` 零变化；加 `--ipinfo` 但无库文件 → 在线兜底（同旧行为）；
  `geo/` 已加入 `.gitignore`，库文件不入 git。

### 测试

- 全量 **483 passed**（新增 `tests/test_geo.py` 离线归一化/回填/下载更新、
  `tests/test_ipinfo.py` 离线优先+在线兜底+双失效降级、`tests/test_eiv.py`
  EIV 判定精确化、`tests/test_shrink_alert.py` 缩水告警，及 score/output 的
  flags/标记/瘦身增补）。

### 待办

- **Docker 四步验收待补跑**（v2.1.1 / v2.2.0-rc1 遗留）：`docker build` →
  `--version` → `--limit 5 --no-speed --outdir /tmp/out` → 检查输出文件。本次
  新增的 `maxminddb` 依赖随 `pip install -r requirements.txt` 一并验证；待在有
  Docker 环境跑通后，在本条补「已于 XX 环境通过」并回填 v2.1.1 / v2.2.0-rc1。

## v2.4.0 — 限流归因 + 字节型限流定位 + 默认体量改 256KB

**限流类型实验结论：CF 的 429 是字节型**（完整数据见
`docs/limiting-experiment-2026-10-21.md`）。

| 组 | 体量 | 并发 | 发起速率 | 429 | 纯净 |
| --- | --- | --- | --- | --- | --- |
| (a) 基线 | 10MB | 8 | 不限(~73/s) | **85%** | 0 |
| (b) 限速降并发 | 10MB | 2 | 2/s | **46%** | 50 |
| (c) 小体量 | 256KB | 8 | 不限 | **0%** | 50 |
| (d) 小体量+生产默认 | 256KB | 8 | 不限 | **0%** | 50 |

- 429 由**单请求体量**主导：10MB 必被限（压到 2 req/s + 并发 2 仍有 46%），
  256KB 在两个不同出口 IP 上都是 0%（424 次请求 0 次 429）。
- 发起速率是次要因素：同样 10MB，73 req/s → 85%，2 req/s → 46%（减半但消不掉）。
- **并发维度已排除**：(b) 在飞峰值实测 2，429 依旧存在。
- **不是累计配额**：(d) ~900 次请求 / 230MB 全程无「先正常后全拒」形态。
- 限速器本身工作正常（(b) 峰值 2 = 上限 2，124 请求耗时 109s ≈ 2 req/s）。

### 行为变更

- **默认 `speed_url` 从 10MB 改为 256KB**（`__down?bytes=262144`）。
  这直接修好了「连续 4+ 轮产出 0 条」：10MB 请求 85% 被 429 拦下，
  256KB 则是 0%。测速阶段 300 候选 × 3 轮共 16s，产出 50 条纯净。
  - `speed_mbps` 的口径随之变为「256KB 段传输速率」，与历史口径（10MB 平均
    速率）**不可直接比较**。要测长连接吞吐请显式用 10MB + `--speed-rate-limit`。
- **共识口径不改**：3 轮共识只剔 9/294（3%），产出 50/50 good。
  原计划「复测轮只判 200+colo 一致+收满、速度只用首轮」**不需要**——
  256KB 的速度测量够稳，噪声没到误杀的程度。
- **速度口径的偏差已实测并写进文档**：同 IP 同链路配对实测，256KB 口径的
  速度只有 10MB 口径的 **约 1/10**（200ms RTT 链路）——256KB 走不完 TCP
  慢启动，测到的是爬坡段平均速率。CI 的 RTT 只有 ~1.5ms，影响小得多，
  但**本地跑会严重低估**，文档给出本地该用的命令
  （10MB + `--speed-rate-limit 1`）。体量选择是**视角相关**的，不是单一
  最优解：要让测量准确就得走出慢启动（体量大），体量大到 10MB 就会撞
  字节型限流——**限速器正是让两者共存的东西**。
- **修：限速器的并发串行化**：原先每个调用方各自算「还要等 W 秒」再各自
  sleep(W)，并发等待者会在**同一刻**醒来同时发起 → 实际发起速率 =
  rate × 并发（实测 8 并发 + 4 req/s 实际发起了 16 req/s）。改成按
  **绝对槽位**排队，实际速率严格等于 rate，突发额度保留。测试锁死间隔
  序列。

### 行为变更

- **盲区候选保底名额（top_n 截断时保证盲区候选至少保留 quota 个）**：
  `quota = max(3, min(5, ceil(top_n * 0.10)))`。名额是 top_n **内**的位置
  （挤占普通候选的位置），**不是额外增加** → 总产出仍 ≤ top_n。
  - **启用条件（第一档）**：盲区候选延迟中位 ≤ 产出延迟中位 + 10ms（数据支持
    时保留，不支持时不硬塞）；
  - **自动关闭**：连续 2 轮延迟差 > 30ms → 配额自动失效（连击数持久化在
    `.ci-state.json`，与空结果连击同一文件、同一写者）。
  - 依据（2026-10-21 18:30 健康期数据）：盲区候选延迟中位 2.2ms vs 产出
    2.0ms（差 **0.2ms**，≈持平），13 个回收候选只进 1 个 —— 它们不是「本质上
    更差」，是「恰好卡在 top_n 边界」。
  - **已端到端验证**（2026-10-21 19:41 UTC，run `39663353857`）：配额启用
    （延迟差 +0.1ms ≤ 10ms，第一档），`quota=5`；日志「回收 16 个 → 最终
    保留 5 个」；写出的 `result/clean-ips.txt` 恰好 50 行、其中恰好 **5 行**
    带「域名可达(无速度数据)」标记。**对照**：配额落地前的 18:33 那轮同样
    50 行里只有 **1 行**带盲区标记 → 贡献从 1 提到 5 是**实测**的。
  - **第二轮复验**（19:52 UTC，run `39664931553`）：延迟差 +1.0ms，仍是第一
    档，回收 29 个 → 保留 5 个，产物同样 50 行 / 5 条盲区标记。**两轮的
    「日志条数 = 文件条数」都成立**。
  - **连续 8 轮观察**（2026-10-21 19:41 → 2026-10-22 09:20 UTC，配额上线后
    全部正式筛选轮）：配额**每轮都启用**（延迟差 ≤1.0ms，全在第一档），
    **「日志条数 = 文件条数」每轮都成立**（产物恒为 50 行 / 5 条盲区标记）。
    - **按判据表检查的结论**：成本侧 **8 轮没有一轮**「超出收紧阈值」（实测
      成本最大 0.4ms，且那轮方向是「被挤掉的更慢」= 配额没吃亏）→
      **保持 quota=5，不收紧**；启用侧「未启用（超过启用阈值 10ms）」连续轮数
      = **0** → 「启用阈值偏严」的长期观察点仍为 0，不动阈值。
    - **「实际挤占数」≠「配额数」**（被数据验证）：有两轮只挤占 **1 个**普通
      候选（盲区候选多，其中 4 个本就在正常 top-50 内），另有一轮挤占满 5 个
      且成本持平 → 打实际挤占数不会把配额影响高估。
    - ⚠️ **统计口径**：`Validate Clash YAML` / `seed-health` 也是定时触发，但跑
      的是 10 个候选的种子池（没有 403 → 没有盲区候选 → 配额那两行不出现），
      **不计入**「配额未启用」的轮次。
  - **新增「配额挤占」日志**（下一轮判读要用）：配额启用时打一行
    `配额挤占：N 个普通候选出局（被挤掉的延迟中位 X ms vs 入选盲区候选延迟中位
    Y ms —— 被挤掉的比入选快/慢 Z ms（收紧阈值 5ms → 超出/未超出收紧阈值））`
    ——**配额的成本侧信号**，与自动关闭看的「收益侧」相互独立。
    - **方向写在文字里**（快/慢/持平），不只给「±Z ms」让人猜符号；符号约定
      与启用阈值一致（`盲区 − 对方` >0 = 盲区更慢）。
    - **「明显更好」定死为 5ms**（`blind_quota_displace_diff_ms`，可调）：被挤掉
      的比入选盲区候选快 >5ms → 标「超出收紧阈值」→ 收紧（quota 减半 / 只保底
      3 个）；≤5ms → 基本持平，配额继续。5ms 是拍的，但比「明显」可操作。
    - ⚠️ **更正一处先前的判断**：10–30ms 区间**配额并不继续生效**——启用阈值
      是 10ms，超过就「未启用」；自动关闭（>30ms×2 轮）是另一套持久机制。
      所以成本侧信号要在 **≤10ms 区间**看：那里聚合中位说「≈持平」，但边际上
      被挤掉的候选可能仍明显更好。判据表见
      `docs/limiting-experiment-2026-10-21.md`。
  - 开关：`blind_quota_enabled` / `blind_quota_ratio` / `blind_quota_min` /
    `blind_quota_max` / `blind_quota_enable_diff_ms` /
    `blind_quota_disable_diff_ms` / `blind_quota_off_rounds`。
  - ⚠️ **目前只有两轮数据**（19:41 差 +0.1ms、19:52 差 +1.0ms，都在第一档）：
    若后续延迟差跳到 >30ms，配额会自动关闭（连续 2 轮后）——这是「数据变了、
    前提不成立」，不是「方案错了」。

### 同时落地（本批）

- **`--probe-domain`（仅 `--single`，默认关闭）**：额外探测一次**普通域名**的
  HTTP 可用性，区分「端口可达」与「应用层可用」——测速端点 403 但普通域名 200
  的就是**探针盲区**（对订阅者可用，只是测不到速度）。复用现成的
  `speedtest.probe_host_status`（403 二次验证用的同一个函数，打的是普通域名
  而**不是**测速端点，口径天然一致），**不是移植 CFST 的做法**。
  - **默认关闭**：关闭时 `--single` 的输出**一字不变**，且**一次请求都不发**
    （判断集中在 `_maybe_probe_domain`，不做成「散在调用处的 if」）。
  - **适用范围**：`--single` 专用。**CI 批量模式不需要也不应该开**——它已经
    在用同一个探测做 403 二次验证了。
  - **输出格式**沿用既有 `--single` 字段风格（值起始列对齐，宽度由测试锁住）。
  - 结论区分三类：普通域名 2xx/3xx →「对订阅者可用」；普通域名 403 →「该
    Host 也不服务（真不可用）」；连接/TLS 层失败 →「不可达（不是盲区）」。

- **分数构成进报告**（报告层变更：明细表多两列「分数」「分数构成」，md + html）：
  `score_result` 现在额外返回 `score_base`（基础 60）、`score_components`
  （各项**净贡献**）、`score_raw`（clamp 前的原始分）、`speed_measured`。
  此前分数只进了 `clean-ips.json`，**人读的报告里根本没有分数**——读者
  无法知道一个节点为什么是 good 或 moderate，只能翻代码。
  - **绝对值**、**净贡献**（加分项 +X、扣分项 −X）：算法是「基础 60 + 各项
    净贡献、总分上限 100」，**不是**「100 减扣分」→ 显示「扣了多少」会让人
    以为还有别的加项；百分比则要再乘一次总分，多一步。
  - **触顶要看得见**：原始分 ≠ 最终分时显示「(原始140→100)」，否则读者
    按构成加不出总分。
  - **速度「未测」≠「0 分的坏节点」**：显示「速度 未测(0)」——速度项记 0 分
    是「没测到速度」，不能被读成「测出 0MB/s」。
  - **分数逐位不变**：重构只是把「就地累加」换成「按组件累加」（数学等价），
    由**重构前**抓的黄金值 `tests/_score_golden.json` 锁住（分数与档位
    一字不差）。产物级断言（报告里真的出现了构成列）+ 变异检验（去掉列 →
    测试变红）都已验证。

- **每轮达标数进报告**（报告层变更：明细表多一列「达标轮次」，md + html）：
  `consensus_speed` 现在额外返回 `rounds_ok`（达到速度门槛的轮数）/
  `rounds_total` / `rounds_measured`（真正测出速度的轮数），随行落到
  `clean-ips.json` 与报告表。
  - **共识是二元的**（过/不过），「3 轮达标 2 轮」与「3 轮全达标」是**不同
    的质量**——前者说明有抖动。**数据本来就在算**（`speeds` 列表里），只是
    没导出 → 零额外测量成本。
  - 选它而不是 CV 的原因：n=3 的变异系数自由度只有 2，是很弱的估计（且对
    **盲区候选不可用**——它们没有速度数据，比不了）；达标率是**成功率**类
    的统计量，n=3 下也稳得多。
  - 没进共识的候选（盲区候选）显示「-」，不是「0/0」。
  - 语义锁定：某轮**有 colo 但速度为 0**（被风控/短响应）→ `rounds_measured`
    少于 total；某轮**压根缺席** → colo 不齐 → 共识直接剔除（既有语义，
    新增测试把它锁住）。

- **抓取层的 mock 测试**（新增 `tests/test_fetcher_retry.py`，16 条）：锁住
  README 的两条**对外承诺**——「单池抓取失败自动重试（指数退避）」与「单池失败
  不影响整体」。此前**没有任何测试引用过** `fetcher.fetch` / `fetch_pool`
  （grep 验证：0 处）→ 「承诺了但没有回归保护」是最隐蔽的一类缺口。
  - 断言的是**行为契约**而非实现细节：尝试次数 = `retries + 1`、退避序列是
    **指数**的（2s, 4s…）、用尽后抛**最后一个**异常、编码回退（utf-8 → gbk）、
    单池失败返回 `(pool, None, err)` 而**不抛**（不抛 = 调用方能继续聚合其余池）。
  - **配置项传递**单列一组：`cfg` 的 8 个取值（含 `rotate_ua` / `jitter`）必须
    **原样**到达 `fetch_pool`——闭包提到模块级后若漏传一个，行为就变了，而
    「重试次数对」这类测试**不一定**能发现（抓取照样成功）。
  - 全部 mock 掉 `urlopen` / `sleep`，**不依赖网络、不真的等待**。
  - **测试有牙已验证**（两次）：故意把指数退避改成固定间隔 → 对应测试变红；
    故意把 UA 改成每次尝试重取 → 对应测试变红。两次都还原后全绿。
- **修：`fetch()` 的 docstring 与实现脱节**——文档写「`rotate_ua`：每次请求
  随机选 UA」，实现是**每次抓取（每个池）取一次**、同池内的重试沿用同一个 UA
  （UA 在重试循环**外面**取）。已按实现改正，并写清取舍：重试是**同一个客户端
  再试**（轮换发生在池与池之间）；若将来**有数据**表明源站按 UA 封禁，把
  `_pick_ua` 挪进重试循环即可（一行），**先有数据再改行为**。
  - 这个脱节是**写测试时才发现的**（断言「每次尝试都重取 UA」与实现不符）→
    印证「文档与实现脱节」这类问题只能靠可执行断言暴露，肉眼读不出来。
- **`_fetch_one` 从嵌套闭包提到模块级 `_fetch_one_pool`**（`main.py`）：**逻辑
  未做任何改动**，只是搬到了可测的位置——原先它在 `main()` 内部，README 写着
  「单池失败不影响整体」却**没法单测**。承诺必须能被测试锁住。
  - **等价性已用 AST 核验**（不是靠眼看）：旧闭包的自由变量 = `{cfg, isp_filter,
    fetcher}` → 新函数把 `cfg` / `isp_filter` 变成**显式参数**、`fetcher` 仍是
    模块级导入 → **无遗漏**；两个函数体去掉 docstring 后 **AST 逐条相同**。
- **新增 `docs/ops-checklist.md`（操作规范）**：把这个仓库上**踩过两次以上**的
  坑写成规范，主要是「Windows 控制台代码页 GBK → `Select-String` 匹配中文
  pattern 静默返回 0 条（不报错）」——曾据此得出「产物里没有盲区标记」的
  **错误结论**，而 Python 读 bytes 立刻得到 5 条。另含：写文件别用
  `Set-Content -Encoding UTF8`（注入 BOM）、测试临时文件用 `tmp_path` /
  `TemporaryDirectory()`（不用裸 `mkdtemp()`、不用固定路径）、**写断言前先写
  意图（不要从实现反推断言——反推的断言只能保证「实现与测试一致」，方向反了
  也会全绿）**、提交前确认远端 HEAD。
- **状态文件只在「内容真的变了」时重写**（判据从「有没有 extra_state」改成
  「状态变了」）：盲区配额的连击数每轮都会作为 `extra_state` 传进来，按旧判据
  会每轮重写状态文件。实测无内容变化时**不重写**（mtime 不变），正常轮次不
  产生额外提交。
- **403 二次验证（探针盲区回收）**：对 403 的候选再打一次**普通 CF 域名**
  （`https://www.cloudflare.com/cdn-cgi/trace`）：200 → 标记 `probe_blind`
  （域名可达、测速端点不可达、**速度未知**）并回收进结果；其它/失败 → 维持
  原判。**403 与 TLS/连接层失败是两类**（前者进二次验证，后者不混进「假阴性」）。
  - 背景：实测 11/11 的 403 IP 打普通 CF 域名都返回 200（带 cf-ray）→
    它们是「测速端点的探针盲区」，**对订阅者完全可用**，只是我们测不到速度。
    测速漏斗测的是「探针可达性」而不是「订阅者可用性」——这个偏差一直存在，
    403 把它显性化了。**每一轮的每个 403 都是一个假阴性**（实测每轮 7–18 个）。
  - 速度缺失（`speed_mbps = None`）在整条链路上原本只有 `filter.py` 的速度
    比较不是 None-safe（`None < 0` 抛 TypeError），已修。
  - **None 跳过速度门槛**（不是「等同于 0」）：速度门槛的语义是「已知速度低于
    X 的剔除」，速度未知 ≠ 速度为 0。若把 None 当 0，一开 `min_speed_mbps>0`
    盲区候选就会被静默剔光，安全网失效。日志会提示这一情形。
  - `speed_mbps` 记 **None 而不是 0**（0 = 测出 0MB/s，None = 没测到）；
    备注加「域名可达(无速度数据)」；报告漏斗注明条数（**按最终结果计**，
    回收数可能被 top_n 截断）。
  - **不改变主漏斗语义**：排序键仍是 `(loss_rate, avg_ms)`，它们本来就不靠
    速度排序；但**没有速度数据**，无法参与速度排序也无法验证带宽。
    `speed_blind_output`：main（默认）/ separate（只记数不加入）/ off。
  - **定位：安全网，不是产出提升**。它与空结果守卫同类——主漏斗因 429/403/网络
    问题产出骤降时防止结果完全空白。**常规轮次它通常不改变输出**（实测某轮
    回收 35 个，但都因延迟不及 top-50 被 top_n 截掉，输出不变）——这是预期
    行为，不是失效。日志给出「回收 N / 最终保留 M」与两者的延迟中位对比，
    可据此判断安全网的触发阈值。
  - **压力测试（2026-10-21 15:21）：安全网可用**。手工构造「主漏斗 100% 崩溃」
    （`--pool` 只注入盲区候选 + `--outdir` 指向空目录以隔离「上一轮结果复用」）
    → 主路径 403×36、纯净 0 → **安全网回收 35 个、实际加入 35 个、最终保留 35 条、
    输出非空**。这是安全网第一次被证明在危机时能交付。
  - **修：安全网一直是空转，却打成功日志**（压测暴露）。盲区候选（403 → 速度 0）
    **从来没进过共识**，而回收时错在**共识幸存者**里找它们 → 一条都找不到；
    日志又打的是回收数而非实际加入数，掩盖了这一点。修法：改在**共识前**的行
    里找（带 avg_ms/loss_rate/tls_ok 的原始行），日志改打**实际加入数**。
    **这个 bug 只有压力测试能暴露**——健康期 M 恒为 0，回收逻辑对不对输出都一样。
  - **判据已先定好**（数据回来直接对号入座，不再讨论一轮）：连续 3 轮 M=0
    且回收数稳定（7–18）→ 接受现状、不调；连续 3 轮 M=0 且回收数 ≥20 →
    触发「给盲区候选留名额」的讨论；M 偶尔 >0 → 按预期工作、不调。
    **阈值 20 的来源**：历史 403 候选数 7–18（跨 6 轮多出口），20 = 历史最大
    值 + 2 的余量（超过历史波动上限）；这个基准是移动的，新轮次刷新最大值时
    应复核。另有一行「M 偶尔 >0 但回收数在涨」→ 加观察标记、看趋势，不立即调。
  - **speed.py 对「速度未知」是中性锚点**（速度项整块跳过、贡献 0 分）：
    相对最快节点少 15 分、相对中间档少 5~10 分、相对很慢节点**多** 10 分
    ——不是被惩罚，只是**不拿速度那档红利**。会翻转分类的只有「延迟
    200-400ms + 丢包 5-15%」一个窄带（good → moderate），而**该窄带在常规
    轮次不显性**（200-400ms 的候选进不了 top-50），只在候选池变薄、延迟门槛
    放宽时生效。**打分在选品之后、不参与筛选** → 只影响报告标签。
  - **不做「换探针 Host」**：那是换测速方法（`__down?bytes=` 只存在于
    speed.cloudflare.com），要重新设计端点、重新标定 `speed_scale`、
    重新验证限流行为——成本与风险都高，不做主路径。
- **429 不是 IP 级别的（实测与该结论一致）**：二次验证打的是**同一个出口、同一个
  目标 IP** 的普通域名，9 次请求里 7×200、2×403、**0 次 429**——若 429 是 IP
  级的，这些请求也会被限。**这个结果与「429 是 endpoint-specific」一致、
  不构成推翻**；但样本只有 9 次、且普通域名响应体只有几百字节（与 256KB 不
  同量级，可能只是没到阈值），所以**主要证据仍是 256KB 700+ 次 0 个 429 vs
  10MB 高比例 429 的体量对照**，不是这 9 次。
- **动态网段信誉方向关闭**：403 的成因是「Host 不被该 IP 服务」，不是网段
  信誉——前提不存在了。文档里那三条前提作为历史记录保留。
- **速度分档按体量标定（`speed_scale`）**：score.py 的速度分档阈值
  （20/10/5/1 MB/s）按 **10MB 口径**标定，256KB 口径下等效严格了约 9 倍。
  新增 `speedtest.score_scale_for_url()` 按 `speed_url` 的体量自动查表
  （10MB→1.0、1MB→5.0、256KB→9.0），把读数换算回 10MB 口径再分档。
  影响范围：高分节点的基础分已把总分推过 100（clamp），速度项看不见——
  主要影响**慢节点/低质节点**的分数与分类。
- **403 网段聚集统计**：每轮按 /16 统计候选数/403 数/比例，候选数 ≥3 且
  403 比例 ≥80% 时打 `[warn]`。实测 172.65.0.0/16 达 15/15(100%)。
  **只告警不排除**。
- **共识剔除按原因拆开**：日志里的「N 轮复测共识：N 条（colo 漂移 / 速度不达标）被剔除」
  拆成可归因的类别——`colo_drift` / `speed_below_threshold` /
  `round_failed:<fail_reason>`（429 / 超时 / 短响应 / 连不上）。
  正常的共识剔除与「某轮被风控或超时拦下」必须能分开：后者说明体量虽小
  仍有隐性限流或网络问题，是完全不同的信号。拆分需要**未过门禁**的原始
  轮次数据（短响应节点在过门禁的数据里已不在），故保留一份 round_raw。
- **空结果守卫 + 连续空结果告警**：见下。
- **`fail_reason` 六类归因** + 状态码优先级显式化。
- **收满剔除层**（报告漏斗）。
- **出口 IP 记录**（`cf-meta-ip`；429 响应不带该头，用 `cdn-cgi/trace` 兜底）。
- **CI 手动传参**（`extra_args` / `label`），限流实验在 runner 上跑。

### 修复（2026-10-22，本地跑实测）

- **「没有盲区候选」的轮次会静默跳过空结果连击更新**：`_BLIND_OFF_STREAK`
  原先只在 `_blind_quota_decision()` 内部用 `global` 赋值，而该函数在
  「盲区候选为空 / 产出为空 / 配额关闭」时**提前 return** → 调用处拼
  `extra_state={"blind_quota_off_streak": _BLIND_OFF_STREAK}` 抛
  `NameError` → 被 `except` 吞成一行 INFO → **连 `empty_streak` 都没更新**。
  连续空结果告警（≥3 轮开 issue）在这些轮次因此永远不会触发——安全网依赖
  另一个函数的副作用，就是这个形态。
  - 触发条件不是边缘情况：**任何一轮没有 403 候选**都会中（本地跑、种子池、
    风控轻的轮次）。CI 上遇到同形态轮次同样失效，只是日志里只有一行 INFO。
  - 修法：连击数改成**显式可空状态**（`None` = 本轮没算过 → 不覆盖旧值；
    「未知 ≠ 0」——写 0 会把跨轮累计清零，自动关闭机制永远攒不满 2 轮）；
    落盘字段由 `_blind_off_extra_state()` 显式给出，写状态抽成
    `_update_streak_state()` 以便直接测试。写盘是「整份读出来 → 只改
    `empty_streak`/`last_clean` → 写回」，所以**旧字段原样保留**，未知时
    **不会写成 `null`**（null 会被下一轮 `int(...)` 炸掉，也会被读侧当成 0）；
    读侧对历史遗留的 null 用 `int(... or 0)` 兜底。
    - **已知边界（不阻塞、未改）**：读侧是 `int(v or 0)`，若状态文件被**手动**
      改成字符串 `"null"`，`int("null" or 0)` 会抛 ValueError——但外层有
      `try/except Exception`，归 0 后继续（实测 streak 0→1，不崩）。程序自己
      不会写出这种形态；要更精确可改成 `isinstance(v, int) else 0`。已加
      行为锁 `test_string_null_in_state_file_does_not_crash`。
  - 每轮开始（`run_once`）重置为 `None`：`--watch` 在同一进程连跑多轮时，
    上一轮的残留值不会被当成这一轮的结果写进状态文件。
  - 回归测试 5 条 + 变异检验（把「未知」改成写 0 → 两条红）。

### 新增（2026-10-23）

- **`--state-file PATH`（本地跑隔离 CI 状态）**：`empty_streak_file` 默认是
  仓库根的 `.ci-state.json`（受版本控制，也是 CI「连续空结果告警」的数据源）。
  上面那个 NameError 修复后，本地跑**真的会写它**——本地空结果轮会把 CI 的
  `empty_streak` 推高，连推 3 次就会误开 issue（修复前是 bug 恰好没写，
  把这个问题掩盖了）。
  - **不传 → `None`**：`config.load` 跳过 → 行为逐字节不变（CI 不传，零影响）。
  - **传路径 → 写到该文件**，仓库 `.ci-state.json` 一个字节都不动；
    **父目录不存在时自动创建**（7c54604 前不建的话 `open()` 的 `OSError` 会被
    `empty_streak_update` 的 `except OSError: pass` 静默吞掉，日志上只剩
    「没写」，很难查）。
    - **已修（2026-10-23，`7c54604`）**：`empty_streak_update` 写状态失败的
      `except OSError: pass` 已改为 `log.warning`——连击数是告警依据，写不
      进去必须可见。原「已知边界」描述一并更正：`os.makedirs` 在
      `main.py` `_update_streak_state` 的 `try` 内、失败走 `log.info`
      （非静默）；静默的只有 filter.py 写路径这一处，现已不静默。
  - **传 `""` → 等同不传**（不报错）。空路径在内部是「禁用状态写入」，
    容易被误当成「用默认值」，故在 override 处归一化为 `None`。
  - **意外的好处**：本地每轮用新目录/新文件 → `empty_streak` 永远从 0 起，
    本地空结果**根本不会**累积到告警阈值——不只是「不污染」，是「不会误报」。
  - 测试 5 条（默认 `None` / 传值到达 overrides 与 cfg / 空串归一化 /
    指定路径写入且仓库文件不变 / 父目录自动创建）；两次变异检验：
    删 `makedirs` → 2 条红，去掉 `or None` → 1 条红。
- **404 的 IP 明细日志（纯观测，不改选择）**：主侧/对照侧各加一行
  `HTTP 404 的 IP（N 个）：…`，与 429/403 同格式。2026-10-23 的 10MB
  实跑出现 `404×6` / `404×3`；带 IP 后复测 **6/6 都是非 CF 主机**
  （nginx / ATS / openresty / IIS，`__down` 与 `/cdn-cgi/trace` 均 404）
  → **404 不是探针盲区，不扩 403 二次验证的分支**。

### 观测口径修正（2026-10-23）

- **出口 IP 日志口径修正（纯观测，不改选择）**：旧日志把测速响应里首个非空
  `cf-meta-ip` 当 runner 出口；外延段（第三方地址反代到 CF）的 `cf-meta-ip`
  是**反代自己的出口**。现在 `main.py` 独立用 `/cdn-cgi/trace` 分别取 runner
  IPv4/IPv6，另起一行记候选侧 `cf-meta-ip`（明确标「非 runner」）；
  `speedtest.probe_egress_ip()` 增加 `family` 参数；新增
  `tests/test_egress_ip.py` 锁 family 透传。第八至十轮实测相同：runner IPv4
  `113.242.117.193` / IPv6 `240e:381:9543:ef00:f903:a958:2a8b:4e9`；候选侧
  第八/九轮为 `2001:df1:7880:4::58e`、第十轮为 `43.168.146.238`（非
  runner，候选侧会变）；三轮 429 为 72.3% → 84.7% → 87.7% 而 runner 出口
  没变。旧轮次没有同口径数据。**选择逻辑未变。**
- **404 / verify_cert 复核**：当前 `verify_cert` 默认 False
  （`config.py:171` / `screener/config_model.py:78`），404 记
  `fail_reason=http_error`；`verify_cert=True` 时记 `connect` +
  `cert_ok=False`（**没有 `cert` 类别**，六类闭集由测试钉死）。所以 404
  与证书校验不矛盾——校验从未开启。`166.88.98.231` 补测后 7/7 个 404 IP
  都是非 CF 主机。
- **攒库统计口径**：文档改为 **IPv4 有速度 / IPv6 有速度 / 盲区** 三组分开
  算；盲区的 ≥5 只表示「域名可达稳定」，不等于速度稳定。第十轮后
  119 行 / 62 unique = 38 + 21 + 3（night 115 行 / 59 unique；evening 4 行 /
  4 unique；≥5 只在 night 组内）。
- **batch 1 落地核对（2026-10-23）**：当前 main 的 `--verify-cert` 是
  `store_true`，两处 `verify_cert` 默认 False；CHANGELOG 2.3.1 已写
  「默认关闭」，没有 Breaking True 声明。`git log --all -S`、stash、分支、
  dangling commit 均无 batch 1 的 True/BooleanOptionalAction 改动；
  blame 停在 81c405e8（2026-10-17）。**batch 1 未进入本仓库，不是部分
  落地**。若后续要改默认值，应作为独立 breaking change 重新评审，不在
  攒库中途做。

## Unreleased — 收满门禁 + 限流归因埋点（v2.4.0 预备）
为「限流类型实验」铺路：先把**收满判定**做实（独立，不影响限流结论），
再把**限流归因所需的埋点**一次铺齐。本轮**只加日志 + 门禁**，不改共识口径。

- **收满门禁（`speed_full_gate`，默认开；`--no-speed-full-gate` 可关）**：要求节点真的交付满请求体量（`total >= URL 的 bytes=`）。
  - 判定用**请求值**而非 `min(requested, Content-Length)`：CL 由对端自报，挂在 CF CDN 后的第三方反代可自报一个大 CL 再只回一小段页面——`min()` 会放过这种，`total >= requested` 才能同时挡住「只回小页面」与「服务端提前断流」两类短响应。
  - 退化链：URL 无 `bytes=` 参数 → 用响应的 `Content-Length` → 都没有 → 不判定（跳过门禁）。EOF（无 CL）路径下 `total` 即实际收到的字节数，判据同样成立。
  - `probe_skipped=True`（分段探测主动放弃）不参与判定——那是主动放弃，不是截断。
  - **系统级护栏**：若短响应占比 ≥50% 且其 `Content-Length` 高度集中（众数占比 ≥80%，即服务端统一截断而非逐节点污染），自动关闭门禁并告警——避免端点语义变化导致整轮归零且无从排查。逐节点、长度各异的短响应照常剔除（正是门禁要拦的目标）。
  - 首轮与复测轮口径一致；门禁在算「进入复测轮的候选」之前生效，短响应节点不进复测。
- **HTTP 状态码入结果**：`speed_one` 返回值新增 `status`（此前 429/403 被静默归入「连接失败（<1s）」，与真连接失败混在一起，无法区分「被 CF 风控」与「不是 CF 节点」）。首轮日志新增状态码分布，429 单独计数。
- **发起速率限制器（`RateLimiter`）**：`speed_rate_limit`（次/秒，0=不限）+ `speed_rate_burst`（突发额度，0=取与速率同值）。全局、跨轮共享的令牌桶。
  - 限速点放在 `speed_one` 层、提交线程池**之前**；放进 `_download` 线程里会被 `asyncio.wait_for` 截断（线程无法取消，超时返回后线程仍在跑，限速形同虚设）。
  - 限速器**必须与 event loop 无关**：main.py 每轮复测调一次 `asyncio.run`（每轮一个新 loop），而 Python 3.10+ 的 `asyncio.Lock/Event` 是 loop-bound 的，跨轮复用会抛 `RuntimeError: ... is bound to a different event loop`。故用 `time.perf_counter()` + `threading.Lock` 自实现。
  - **限「发起速率」≠ 限「并发」**：`speed_timeout=10s` 时 2 req/s 的稳态在飞数约 20（Little's law），可能高于默认并发 8。降并发需另用 `speed_concurrency`，两者正交。
- **在飞下载峰值**：`SpeedTester` 内部计数器（ground truth）。信号量只约束「进入 `speed_one` 的任务数」，而线程在 asyncio 超时后不会被真正取消、仍可能占着连接——实际并发可能高于信号量。日志新增该峰值，用于验证「有效并发 = min(信号量, 线程池大小)」的推断。
- **网段分布诊断**：在 `speed_max_candidates` **截断前**统计候选的网段分布（IPv4 按 /16、IPv6 按 /48），输出网段数、Top1 占比与 Top10 明细。排序不改变集合、截断才改变，故取样点必须在截断之前。用于决定「网段限额」的粒度（CF 优选 IP 常聚集在少数前缀，盲目按 /16 限额可能误伤优质段）。
- **失败归因分类（`fail_reason`，六类）**：`rate_limited`（429）/ `forbidden`（403）/ `http_error`（其它非 200）/ `timeout`（吃满超时）/ `short_response`（200 但未收满）/ `connect`（连不上）。
  - **`deadline_hit` 归入 `timeout`，不新增类别**——它是「吃满超时」的一种成因（带宽/网络受限），与 socket 读超时、asyncio 整体超时、下载中途连接中断同属一类（口径：**下载未在时间窗口内完成**）。
  - 此前「没速度」只按耗时粗分为「连接失败 / 超时」两类，429 与 403 混在「连接失败」里，无法归因。现在首轮日志输出分类明细。
- **报告漏斗补「收满剔除」层**：`解析 → 保留 → 已测 → 测速 N → 收满剔除 M → 纯净`。收满门禁是 v2.4.0 的行为变更，跨版本对比漏斗时必须能把「门禁剔除的」与「其他原因剔除的」分开，否则口径不可比。
- **记录出口 IP**：测速结果新增 `client_ip`（取自响应的 `cf-meta-ip` 头，CF 回给客户端的本机出口地址，**无需额外请求**），日志输出「出口 IP（cf-meta-ip）」。限流实验必须记录它：不同出口 IP 的限流配额不同，429 比例不可跨出口比较。（**2026-10-23 更正**：`cf-meta-ip` 对直连 CF 边缘才是 runner 出口；对外延段是反代自己的出口。旧日志「出口 IP（cf-meta-ip）」已改为独立 trace 的 runner IPv4/IPv6 + 候选侧单列，见上。）
- **空结果守卫（`fail_on_empty_result`，默认开）**：批量模式产出 0 条纯净 IP 时 `main.py` 以退出码 3 退出 → CI 变红（GitHub 发失败通知）+ **「提交结果」步骤被跳过** → 仓库 `result/` 保留上一轮好结果，不再被空文件覆盖。报告 artifact 改为 `if: always()` 上传，失败时也能拿到本轮漏斗与归因数据。
  - 起因：2026-10-19 起连续 4 轮产出 0 条（CF 风控 429 把测速全拦下），工作流却一直「success」并把已有的好结果覆盖成空文件，全程无报错。
- **连续空结果告警（第二层闭环）**：CI 变红只对「看 CI 历史的人」有效，定时任务没人盯——故再加主动告警：
  - 连击数记在仓库根的 `.ci-state.json`（**不进 `result/`**：空结果时 `result/` 不会被提交，计数必须活在别处才能跨轮累计）；只在连击数变化时重写 → 正常轮次不产生额外提交。
  - 连击数 ≥ 阈值（`empty_streak_alert_threshold`，默认 3）时**自动开 GitHub issue**（`issues: write` 权限），恢复正常后自动关闭。
  - 报告顶部显式打出 `⚠️ 已连续 N 轮空结果`（md + html）。
- **出口 IP 兜底**：实测 **429 响应不带 `cf-meta-ip`（0/24）**，而 429 恰恰是最需要出口 IP 的场景 → 测速响应里没拿到时，改用一次独立的 `GET /cdn-cgi/trace` 兜底（`speedtest.probe_egress_ip()`），仍失败则如实标注「不可得」。（**2026-10-23 更正**：runner 出口现在始终走独立 trace，不再优先用测速响应的 `cf-meta-ip`——外延段的那个值是反代出口，不是 runner。）
- **`fail_reason` 优先级显式化**：文档与代码里写死判定顺序 —— **先判状态码**（429 → rate_limited、403 → forbidden、其它非 200 → http_error）**再判收满**（200 但短 → short_response）。429 的响应体本身就很短，但它必须归 `rate_limited`，绝不能同时被算成 `short_response`（否则收满门禁的统计会混入风控节点）。有测试钉死。
- **收满剔除层只剔 `short_response`**：门禁条件从 `full_ok is False` 改为显式的 `fail_reason == "short_response"`，并加测试断言「门禁剔除的集合 == short_response 的集合」。429/403/超时/连不上各有各的归因层，不归收满门禁管——混进来「收满剔除 M」这一层就没意义了，跨版本对比漏斗也不干净。
- **CI 支持手动传参（限流实验用）**：`workflow_dispatch` 新增 `extra_args`（追加给 main.py）与 `label`（本次运行标签）两个输入；关键指标自动汇总到 job summary。实验必须在 runner 上跑才能与基线同 vantage。
- 280 passed（新增 63 个测试：bytes= 解析、收满判定三分支、门禁应用与「只剔 short_response」等价性、系统级护栏、截止时间（超时≠短响应）、`fail_reason` 六类归因与优先级（含「429 短响应体不归 short_response」）、门禁默认开启的钉死测试、空结果守卫、连续空结果连击计数、限速器速率/突发/跨 event loop 可用、报告漏斗「收满剔除」层）。
- **修：测速计时改用 `time.perf_counter()`**：`time.time()` 与 `time.monotonic()` 在 Windows 上分辨率仅 ~15.6ms，快速下载（如 256KB 档位）会算出 `elapsed=0` → 速度被判 0 → 节点被静默丢弃。`perf_counter` 走 QueryPerformanceCounter（~100ns）。Linux CI 上无影响。
- **修：下载线程的绝对截止时间（`deadline`）**：socket 的超时是「每次操作」计时，对端持续慢速送数据时会被不断重置——线程迟迟不退出、一直占着连接，而 `asyncio.wait_for` 超时后任务已返回（信号量已释放），于是**实际并发被动超过上限、后续请求排队等不到线程**。现在每次读取前把 socket 超时收紧到「剩余时间」，保证线程在截止时间内退出，不留孤儿线程。
  - 副作用（有意）：到达截止时间归类为**超时**（速度 0、`deadline_hit=True`），**不算短响应**——否则带宽受限的节点会被误判成「伪造 cf-ray 的反代」，污染收满门禁的统计与系统级护栏。
  - 这条同时让「有效并发 = min(信号量, 线程池大小)」这个前提在慢链路下也成立，第 2 步的限流实验才能把并发当受控变量。
- 266 passed（新增 49 个测试：bytes= 解析、收满判定三分支、门禁应用、系统级护栏、截止时间（超时≠短响应）、`fail_reason` 六类归因与 `deadline_hit`→timeout 归类、门禁默认开启的钉死测试、空结果守卫、限速器速率/突发/跨 event loop 可用、报告漏斗「收满剔除」层）。
- **⚠️ 产出基线已变**：收满门禁**默认开启**（`speed_full_gate` / `--no-speed-full-gate`），是行为变更。跨版本对比漏斗时用报告里新增的「收满剔除」层区分「门禁剔除」与「其他原因剔除」；v2.3.x 及更早的历史数据没有这一层。README「输出口径」节已标注。

## Unreleased — 诊断埋点（零行为变更）

为决定「是否默认开启证书校验（v2.4.0）」与「是否拉高速测候选上限」提供数据，本轮只加日志，**不改变任何筛选结果**。

- 连通性身份诊断：连通性阶段原本也用 `CERT_NONE`（只验证有人应答 TLS 握手）。现在在普通握手成功后，额外做一次受信握手（受信 CA 链 + 主机名匹配，仅统计、不筛选），结果新增 `cert_ok`（None=未做/False=不可信/True=可信）；日志输出「身份诊断：TLS 握手通过 X / 其中证书可信 Y（Z%）」。Y 远小于 X 说明候选池被非 CF 主机污染，拉高速测上限是浪费；Y≈X 才说明瓶颈在 runner 带宽/并发。
- 测速首轮失败拆分：原先「N 条下载失败/超时」把两类相反含义的失败合并。现按真实耗时拆为「连接失败（0 字节，<1s）」与「超时（吃满）」，并打印自适应门槛 `T`。秒级失败=不应答测速文件的非 CF 主机（拉高上限无用）；吃满超时=runner 带宽/并发受限（拉高上限配合降并发/早退才有意义）。
- 抽出 `speed_threshold()` 供共识判定与日志共用，门槛口径单一；测速失败返回的 `time_s` 由固定 0 改为真实耗时（仅影响该诊断字段，不影响速度与筛选）。
- 217 passed（新增 1 个测试：受信握手失败时 `cert_ok=False` 但 `tls_ok` 仍为 True，不参与筛选）。

## 2.3.1 — 2026-10-17

修复 cf-ray 身份漏洞（P1-5）：测速阶段 TLS 不校验证书（`CERT_NONE`），而 cf-ray 只是可被任意反代伪造的 HTTP 头，导致一个挂在 CF CDN 后的第三方反代（实测混入过 Comcast 住宅段 `72.18.132.149`，自报 `cf-ray: …-DEN`）能凭伪造头进入结果。

- 新增测速 TLS 证书身份校验（`verify_cert` / `--verify-cert`，**默认关闭**）：
  - 开启后用 SNI=speed.cloudflare.com 做完整证书校验（受信 CA 链 + 主机名匹配），只有真 Cloudflare 边缘能出示有效证书；自有/自签证书的伪造反代握手失败、测速 0 速度并被剔除
  - 不依赖 IP 段，因此**保留外延段**：非公告段但确为 CF 边缘的地址照常出示有效证书、照样保留；区别于 `--cf-net-strict`（会连外延段一起丢）
  - 测速结果新增 `cert_ok`（None=未校验/True=可信/False=校验失败）与 `server`（Server 响应头）字段；`cert_ok=False` 在共识阶段天然 0 速度出局，门禁再做一次显式计数
  - 默认关闭，首次开启建议单独观察一轮，避免与其它筛选改动混淆
- 文档：README 补「首轮失败即出局、不参与后续轮次」的共识口径说明
- 联网冒烟验证：真 CF 边缘（SNI=speed.cloudflare.com）cert_ok=True；自有证书非 CF 主机（百度/腾讯）cert_ok=False、0 速度被挡
- 216 passed（新增 6 个测试：受信上下文装配 2、cert_ok 随共识透传 4）

## 2.3.0 — 2026-10-17

修复"单轮随机截断导致结果几乎不可复现"：单轮按噪声排序截 300 个候选再测速，等价于随机抽样，偶发达标节点会混入。改为多轮独立复测 + 共识。

- 测速多轮复测共识（默认 3 轮，`speed_rounds`）：
  - 第 1 轮全量测速；后续轮只复测第 1 轮下载成功的节点（避免浪费带宽）
  - colo 机房码要求**全部轮次一致**（取一致值），漂移节点剔除
  - 速度要求**至少 n-1 轮**达到自适应门槛，门槛 `T = k × 首轮成功速度中位数`（默认 k=0.3，`speed_consensus_k`），随 runner 带宽自适应，不写死绝对值
  - 最终速度取各轮中位数；连通性阶段的 avg_ms 在各轮固定、不回填，保证各轮独立采样
  - CLI：`--speed-rounds`、`--speed-consensus-k`；`--speed-rounds 1` 退回旧的单轮逻辑
- 报告漏斗补"测速候选"层：完整链路为 解析候选 → 已测 → 测速候选（截断后）→ 纯净，修正此前把通过率错报成 纯净/已测（漏掉 300 截断）的问题；`--no-speed` 时该层不显示
- 删除 3 个零命中候选池（合计约 15% 候选预算、0 产出）：blackmatrix7 的 Clash Cloudflare 规则表（非候选源）、kinghui-001 full_ips.txt、cmliu addressesapi.txt
- 说明：若把 `min_speed_mbps` 设为 >0，会同时激活 1MB 分段探测，此时 `speed_mbps` 语义为"首个 1MB 的瞬时速率"，与历史的"10MB 平均速率"不可直接比较
- 210 passed（新增 10 个测试：共识判定 8 个、漏斗层 2 个）

## 2.2.0 — 2026-10-17

rc1 之后的收尾：
- 旧节点自动重筛：每次运行读取上次 clean-ips.json，把旧 IP 加入候选池一起重测，合格保留、失效淘汰
- TLS 指纹（JARM 简化版）：TLS 握手后记录版本 + 密码套件，结果新增 `tls_fp` 字段
- 候选池新增 ip.ehb.cc.cd 源
- CI：所有 workflow 升级到 Node 24 actions（checkout v5 / setup-python v6 / upload-artifact v5），统一 Python 3.12
- validate-mihomo workflow 每 4 小时定时触发，已在真实 Mihomo 中验证 clash.yaml 加载通过

## 2.2.0-rc1 — 2026-10-14

预发布版本，待 Mihomo 手动验证 clash.yaml 后转正。

### PR 1：原子写入（screener/atomic.py）
- 所有输出文件改用 atomic_write（.tmp + os.replace），避免中断时留下半截文件
- 跨平台行尾统一为 LF
- 输出行为黄金文件锁定（tests/golden/），后续改动字节对比兜底

### PR 2.5：tester.py 测试覆盖（12% → 69%）
- 补 parse_proxy_url / probe_one 开关组合 / TCP 超时 / loopback / TLS 失败路径
- 183 passed

### PR 2：有界 wait_closed
- 三个 probe 函数（tcp/tls/http）close 后用 asyncio.wait_for(wait_closed, 0.5s) 包一层
- 超时主动 abort() 释放 FD，避免 FIN_WAIT_2 堆积
- 行为验证：延迟波动 -2.6%（< 20% 噪声阈值）
- 192 passed

### PR 3.5：config 字段审计
- 74 字段自动提取 + Pydantic 写法对照
- PR 3 决策清单（coerce / extra=ignore / 保持现有默认值）

### PR 3：Pydantic v2 配置模型
- 新增 screener/config_model.py：PoolItem / SeedSourceItem / AppConfig
- load() 返回 AppConfig 实例，dict 兼容层（__getitem__/__contains__/get）保证现有 cfg["key"] 调用不变
- 兼容层 v2.3 末移除
- 200 passed

### PR 4：Clash YAML Jinja2 模板
- clash_proxies.yaml 输出改用 Jinja2 模板（screener/templates/clash.yaml.j2）
- 输出格式与 golden 字节一致
- **clash.yaml 是 trojan 骨架**：password 字段为占位符 "YOUR_PASSWORD"，需用户自行填写

### 已知待验证
- clash.yaml 尚未在真实 Mihomo 中加载验证（本机无 docker/Mihomo）
- Docker 镜像四步验收仍待执行

## 2.1.1 — 2026-10-14

端到端测试补全（把 v2.0.0 里"接口已落但未验证"的模块补到可测）：

- 新增 `tests/test_distributed.py`（5 个用例）：worker `/probe` 成功 / 失败 500、master 分片并发汇总、worker 故障时 master 不崩（return_exceptions=True 容错）、`--help` 正常
- 新增 `tests/test_webui.py`（5 个用例）：`GET /` 返回 200 含启动按钮和报告入口、`POST /scan` 不真起 subprocess（monkeypatch Popen）、`GET /report` 在文件缺失/存在两种形态下都正确响应、`--help` 正常
- `screener/webui.py` 抽出 `_make_app()` 便于测试；版本号从硬编码 `v2.0.0` 改为动态读 `main.__version__`
- 合计 **128 passed**（118 → 128）

**依赖边界说明**：`aiohttp` 原本只用于 CIDR 种子源并发抓取；本轮 Web GUI 测试用 `aiohttp.TestClient` 直调应用（不起真端口），因此 aiohttp 同时是 Web GUI 运行时和测试依赖。Web GUI **不是**纯标准库 `http.server` 实现。

**Docker 支持状态（待验证，勿误认为已可用）**：`Dockerfile`、`docker-compose.yml`、`.dockerignore` 均已就位，但以下 4 条端到端验收**尚未在任何环境跑过**：
1. `docker build -t cf-ip-screener .` 成功
2. `docker run --rm cf-ip-screener --version` 输出 `2.1.1`
3. 镜像内 `pytest` 全绿
4. `docker compose up` 能按 6h 轮次正常启动、不立即退出

本机无 docker daemon，上述验证需在装好 Docker Desktop / Linux docker engine 的环境执行。跑通前请不要把 Docker 部署写进使用文档的"已验证功能"清单。

## 2.1.0 — 2026-10-14

借鉴 [one-ip](https://github.com/zhihui-hu/one-ip) `/api/ip/health` 的输出契约（其 score 透传第三方 ip.net.coffee；本模块**纯本地打分**，不引入外部 API）：

- 新增 `screener/score.py`：基于实测信号（延迟/丢包/速度/TLS/cf-ray/原生段/ipinfo）本地计算 **0-100 综合分**
- status 分级：`score>=75 good / >=45 moderate / <45 poor`；探测失败返回 `score=null / status=unknown`
- 每条结果输出 8 个规范化 flags（residential/datacenter/mobile/vpn/proxy/tor/crawler/abuser），未知字段保持 `null` 不臆断为 false
- clean-ips.json（含按运营商分文件）每条新增 4 个字段：`score`(0-100 整数或 null)、`status`(good/moderate/poor/unknown)、`checked_at`(ISO8601)、`flags`(8 字段对象)。**向后兼容**：旧字段（ip/port/avg_ms/loss_rate/tls_ok/colo/native/speed_mbps/remark/ipinfo 等）保持不变；下游解析脚本若假设固定字段集，需容忍新增字段
- 未启用 `--ipinfo` 时，flags 中 `residential/datacenter/mobile/proxy` 为 `null`（无法判定），vpn/tor/crawler/abuser 始终为 `null`（ip-api 不提供）
- 新增 7 个单元测试，合计 **118 passed**

## 2.0.0 — 2026-10-14

升级清单全量落地（15 条建议 → 19 项，除既有单元测试外全部新增）：

### 性能与算法
- 贝叶斯优先（Thompson Sampling）：`bayes_priority` 从历史结果分配测速预算（`screener/bayes.py`）
- 动态并发：`auto_concurrency` 按候选量分级（≤100→50 / ≤500→100 / 其余 200）
- 多轮延迟跳过首次握手：`latency_warmup`（warmup 轮结果丢弃）

### 功能与集成
- DNS 自动化（安全形态）：默认关闭，凭证只读环境变量，缺任一条件不发请求（`screener/dns_push.py`）
- HTTP/1.1 首字节探测：`http_check`（GET /cdn-cgi/trace）
- 客户端配置导出：clash / xray / sing-box 骨架（`screener/output.py`）
- 配置热重载：`--watch` / `--interval`（config.py mtime 检测）
- 通知机制：`alert_webhook` 单出口摘要推送（`screener/notify.py`）

### 架构
- 插件化系统：`plugins_enabled` + `screener/plugins/` 第三方注册（候选源/测试器/筛选器）
- 分布式扫描：master 分片 → worker 探测服务 → 汇总（`screener/distributed.py`）
- Docker 容器化：Dockerfile + docker-compose.yml（默认 6h 热重载轮）
- 本地 Web GUI：`python -m screener.webui`（状态页 / 启动扫描 / 查看报告）

### 用户体验
- 交互式报告：report.html 引入 ECharts 5 柱图 + IP 明细表点击排序
- `--version`（v2.0.0）
- 分级日志：`--log-file` / `--log-level`（`screener/logging_setup.py`）

### 安全与反检测
- 纯净度校验：画像后按 `purity_reject_proxy` 剔除代理/VPN 标记 IP
- UA 轮换（内置 UA 池）+ 抓取前随机抖动（`request_jitter_max`）
- 代理池探测：HTTP CONNECT 隧道 + Basic Auth（`tester.parse_proxy_url` / `_open_proxy_tunnel`）

### 工程
- 新单元测试 26 个（bayes / notify / plugins / dns_push / 客户端导出 / 日志 / 报告 HTML），合计 **111 passed**

## 1.0.0 — 2026-09

- 可选 CIDR 种子源：段级 × 段内两层抽样，aiohttp 并发抓取（`962c4d1`）
- 边缘网站爬虫：wetest.vip 表格 + zoroaaa 正文双解析，6 个带地区标记文本池（`88b3735`）
- 种子源健康检查：探活 + 格式嗅探，CI 每日 03:00 UTC（`1e0c531`）
- 多端口探测 `--ports`、按运营商分流、TLS 校验、真实测速、IP 画像等基础能力

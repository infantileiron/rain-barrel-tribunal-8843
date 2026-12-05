# 檐下学社·雨水桶课程推荐熔断

雨水桶补贴服务为不同片区的申请人推荐有接待能力的安装课程，预约停摆时隔离有问题的课程渠道。

## 本地运行

运行环境为 Python 3.11.2。只使用标准库，SQLite 以 WAL 模式保存状态。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app deltas --limit 4
python3 -m app --actor demo-viewer --role viewer search examples/query.json
python3 -m app --actor demo-viewer --role viewer search examples/dirty-query.json
python3 -m app operate examples/operation.json --key sample-operation
python3 -m unittest
```

正常样例首条结果为 `RB-N1`。异常样例命令报告结构化输入错误。

## 业务流程

- 按片区时段与线下接待能力筛选课程
- 申请人凭曝光凭证提交实际签到结果
- 根据近期异常和有效样本隔离渠道
- 熔断尾期仅向少量申请人试探恢复

半开试探期间，每个渠道最多保留两张待回执凭证，并发的申领不会超发；同一申请重试只读回原凭证。
同一次试探收到两份签到回执后才恢复常规推荐；出现失败回执或凭证超时未回执则重新隔离一个冷却期。
前一次试探的回执不参与本次恢复。目录发布或回退后，已发出的凭证仍可在自身有效期内交回执，待回执凭证继续占用试探名额。

## HTTP 服务

设置三个不同的 CATALOG_*_TOKEN 后运行 `python3 -m app serve --seed`。使用 Docker 时，也可运行 `docker compose up --build`。默认绑定同机的 8000 端口。

可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)。

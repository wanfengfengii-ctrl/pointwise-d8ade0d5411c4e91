# 榆桥展馆讲解提示服务

策展员把当天的展签、讲解提示、音型和允许并项的关系冻结成班稿。值班员按指定版开班发单。导览台实收后可离线办理，接班员从固定场册核对现场实际发生的提示及出处。台端以持久化的模拟实响事件代表现场动作。

## 运行

使用 Python 3.11 标准库。平台物化项目后提供 `check_project.py`，它运行完整的 `tests` 发现套件。

```sh
python3 -B check_project.py
python3 -B example.py
```

也可以在项目目录手动启动三个本机服务。数据库路径应位于项目内或使用者指定的演练目录。服务启动只创建缺失的结构。样例脚本使用独立临时库显式登记样例，退出后清理。

```sh
python3 -B -m terminal.http --id A --db terminal-a.sqlite3 --port 8101
python3 -B -m terminal.http --id B --db terminal-b.sqlite3 --port 8102
python3 -B -m desk.http --db desk.sqlite3 --port 8100 --terminal A=http://127.0.0.1:8101 --terminal B=http://127.0.0.1:8102
```

## 值班台 JSON HTTP

| 方法与路径 | 输入 | 结果 |
| --- | --- | --- |
| `POST /freeze` | `edition_id`、`signs`、`tones`、`cues`、`pairs`。可直接提交 `sample.json` | 返回 `edition_id` 和 `state=frozen` |
| `GET /editions` | 查询参数 `edition_id` | 冻结班稿快照 |
| `POST /start` | `shift_id`、`edition_id` | 绑定冻结版本的班次 |
| `GET /shifts` | 查询参数 `shift_id` | 班次状态及册号 |
| `POST /issue` | `request_id`、`shift_id`、`cue_id`、`terminal_id` | 原单完整报文，可交指定台实收 |
| `POST /merge` | `request_id`、`shift_id`、`left_cue_id`、`right_cue_id` | `200 established`、`202 pending` 或 `409 conflict` |
| `GET /status` | 查询参数 `shift_id` 和 `cue_id`，或单独 `order_id` | 并项状态、实响状态、查实原执与绑定出处 |
| `POST /close` | `request_id`、`shift_id` | `200` 固定场册或 `202` 待查原单清单 |
| `GET /books` | 查询参数 `book_id` | 原册快照，未知册号返回 `404` |

班稿内三类身份分别唯一，提示可有相同展示文字。每个配对由同版内两个不同提示号组成。同一个配对只登记一次。每个当班提示签发一张原单，原单保存班次、提示、冻结版、展签、音型、音型源及指定台。发单成功后可立即向指定台投递，也可稍后投递。

并项、实响和收班各有可观察状态。并项成立时，两提示查询归到保留原单，原单查询继续读取各自的现场结局。未查实为 `unresolved`，其 `receipt` 为 `null`。已成立的并项请求复领原答复，实时实响状态通过 `/status` 读取。两台均已响时报并项冲突，两条原执各自可查。一次并项处理同班两个原提示，已成立关系保持固定。待查期间可重投原请求。发单、并项、收班各自绑定请求号与原参数，异参返回 `409 request_argument_mismatch`。

## 导览台 JSON HTTP

| 方法与路径 | 输入 | 结果 |
| --- | --- | --- |
| `POST /receive` | 发单返回的完整原单报文 | 持久实收或返回已有终局 |
| `POST /ring` | `order_id`、`event_position` | 首响原执或同参复领；错台或未实收的单无资格，退出旧单返回 `409 order_retired` |
| `POST /retire` | 发单返回的完整原单报文 | 持久未响退出或返还先提交的实响原执 |
| `GET /result` | 查询参数 `order_id` | `waiting`、`rang` 或 `retired` 的当前原号结果 |
| `GET /events` | 无参数 | 台端持久模拟实响，按本台次序列出 |

`event_position` 是演练现场提供的正整数序位。同班真实动作使用彼此不同且可比较的序位。台内次序由各台独立生成，从 1 起计。首次实响提交后两个次序均固定，按原号和原序位复领不增加实响。命令格式错误为 `400`，班稿业务引用校核失败为 `422`，未知已登记对象为 `404`，参数冲突或资格冲突为 `409`。服务仅绑定本机回环地址，供本机值班客户端及演练夹具使用。

收班以实际签发的全班原单为范围。未实收、仅无实响或证据校验失败的结果均等候核实，正式退出是确定结局。场册每条记录对应一份实响原执，保留该实响归属的提示号和实际原单出处。相同音型的独立实响分别入册。场册按现场序位排列，重复序位会报 `ambiguous_event_order` 并保持班次开放。已固定场册可按原号复领。

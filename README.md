# 丝网课校样工作台

社区艺术中心的教师签发校样并领取固定成样。印台师傅按纸号核对落点，逐层登记实际落印。版务师傅确认原纸已完印后签发洗版许可，洗版后可按新任次复用同一网版。

## 启动和核验

使用 Python 3.11 标准库。在项目目录运行：

```sh
python3 -B -m press.web --directory workshop-day --port 8000
python3 -B check_project.py
python3 -B -m tests.workshop_fixture
```

第一条命令启动本机工作台，在浏览器打开 `http://127.0.0.1:8000/`。检查和演示可以独立运行。`check_project.py` 是控制台物化时提供的完整回归入口。演示从 `examples/lesson.json` 读取资料，在临时目录通过本机 HTTP 完成套印和清洗交还。

## 一天的工作

1. 版务登记装版和标记。历史任次可按号查看。
2. 教师输入纸幅、偏移和有序图层，签发固定校样。图层栏接受 `[{"name":"底色","cells":[[0,0]]},{"name":"面色","cells":[[1,1]]}]` 这样的 JSON。
3. 用校样号领纸。一个校样可供多张纸独立实作，领纸原号可重复使用来取回同一张纸。
4. 打开原纸，核对固定落点，再按该页的原表单落印底色。
5. 回到原纸页逐层续印。实作响应丢失时可重投原表单，或在办理中的原纸页查原请求号。
6. 所需图层齐备后完印。原纸页可定位样件，每层保留各自的格位和实印出处。
7. 版务申请清洗。待核时用原号继续办理；因在办原纸拒绝的申请保留原结局，完印后用新号申请。获准后凭该许可实洗。
8. 洗后重装可沿用标记文字，新校样使用新任次。旧未办起印失效，已办原执和旧样可照常查回。

格位是零基整数行列。行列分别加对应偏移，保留图层输入顺序，层内按行列排序并去重。两行三列的纸向右移一格时，`[0,0]` 和 `[1,1]` 分别落在 `[0,1]` 和 `[1,2]`。空层、重复层名、非整数、非正纸幅和任一平移后越幅均拒签整份校样。多层覆盖同一格时仍须逐层有实际原执。

## 网页接口

写入使用 `application/x-www-form-urlencoded`。表单中的原号和标识可原样提交，结果页含可读业务状态及 `pre#details` JSON 明细。

| 方法和路径 | 参数及结果 |
| --- | --- |
| `GET /` | 当前装版、校样与领纸表单、当前版务动作 |
| `POST /mounts` | `mark`，初始任次 |
| `GET /mounts/{id}` | 指定任次和状态 |
| `POST /mounts/return` | `mount_id, mark`，洗后新任次 |
| `POST /proofs` | `mount_id, rows, columns, dr, dc, layers`，固定校样 |
| `GET /proofs/{id}` | 固定校样明细 |
| `POST /papers` | `proof_id, request_id`，原纸及绑定 |
| `GET /papers/{id}` | 纸次、校样、进度和可办表单 |
| `POST /print` | `paper_id, layer, request_id`，逐层原执或业务结局 |
| `GET /print/{request_id}` | 按原号查看表单办理状态及已办原执 |
| `POST /finish` | `paper_id, request_id`，完印和样件号 |
| `GET /finish/{request_id}` | 按原号查看完印结果 |
| `GET /papers/{id}/sample` | 按原纸号查询固定样件 |
| `GET /samples/{id}` | 按样件号读取固定的有序原样和逐层出处 |
| `POST /wash` | `mount_id, request_id, action`，`apply` 申请，`perform` 实洗 |
| `GET /wash/{request_id}` | 按原号查看许可、待核理由或实际清洗原执 |

非法输入返回 400，找不到原纸、样件或原号返回 404，异参重投、缺层、已失效或资格冲突返回 409，待核返回 202。初次落印同原号同参可查原执，续印沿用原纸的固定校样。开页登记的请求只用于对应纸和层。查回原实印或实际清洗原执不会重复实作。清洗申请显示待核时仍可办理有效的同标记试印。

Python 业务入口分别为 `proof.issue.make_proof`、`paper.issue.issue_paper`、`press.forms.print_page`、`press.submissions.print_layer`、`paper.finish.finish_paper`、`sample.read.read_sample`、`screen.wash.wash_screen` 和 `screen.return_mount.mount_screen`。`press.workbench.open_workbench` 提供两个本地事务入口。领域函数接收相应所有者的连接，写入方使用其写事务。`press.web` 负责跨台传递装版状态和现场回报。初次落印送达时，版务在可用任次下登记对应原纸的待核通知，印台随后提交实印，正常交付回执时回报码送达版务。先完成再收到迟到的起印回报时，原纸仍为完印。回执失答可按原号核回并补送回报。

双纸同刮另见 `DOUBLE_PULL.md`。`press.duos` 负责双纸单、占用与记账，`press.courier` 签发和校验两端的单字段交接件，`press.rigwork` 保存台架工单并驱动 `press.rig.RawRig`，`press.duopage` 渲染两端的网页。工作台用 `--directory workshop-day`，台架用 `--rig --directory rig-day` 独立办理。

工作目录保存独立的 `press.sqlite3` 和 `screen.sqlite3`。重复打开目录只建立缺少的结构，保留既有校样、用户填写的标记、纸次、样件及原执。样例经正常入口录入。物理实作以已提交的印台原执和纸次记录为准。

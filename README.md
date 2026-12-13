# 楼层与空间单元模型

SQLAlchemy 2 模型和 PostgreSQL 16 Alembic 迁移。楼层与空间单元的编码分别在会所内唯一。空间单元与楼层的组合外键同时包含组织和会所，批量写入也会检查归属。以下数据结构使用虚构测试记录。

| 表 | 字段和约束 |
| --- | --- |
| 两表 | `id`、`org_id`、`site_id`、`created_by` 使用 UUID，`id` 是主键。`created_at`、`updated_at`、`deleted_at` 为带时区时间戳，`deleted_at` 可空。 |
| `floor` | `code`、`name`，`rentable_area numeric(12,2)` 单位为平方米。`(site_id, code)` 唯一。 |
| `space_unit` | `floor_id` 与 `org_id`、`site_id` 一起引用楼层。`(site_id, code)` 唯一。`name`、`unit_type`、`area numeric(12,2)`、`workstation_count integer`、可空 `orientation`、`facilities jsonb`、`counts_for_occupancy boolean`、`status`。 |
| 空间类型 | `private_office` 独立办公室，`open_area` 开放工位区，`meeting_room` 会议室，`talk_room` 洽谈室，`multi_hall` 多功能厅，`studio` 录音间。 |
| 状态 | `available`、`reserved`、`leased`、`maintenance`、`disabled`，默认 `available`。 |

数据库插入触发器按 `unit_type` 填充缺省的出租率标志，四类共享空间为 `false`，独立办公室和开放工位为 `true`。显式指定 `true` 或 `false` 时保留原值。普通类型变更应和业务确认后的出租率标志调整一起提交。设施是 JSON 对象，默认 `{}`。面积与工位数量只能为非负。按会所和楼层查空间、按会所和状态查空间时可用对应组合索引。软删除保留原编码，便于追溯历史。

## 在本机执行验收

使用 Python 3.11+ 和 `PG_BIN` 指定的 PostgreSQL 16。临时实例通过 0700 Unix socket 隔离，运行后关闭并清除实例目录。现有部署使用 `SPACE_MODEL_DATABASE_URL` 环境变量，接入时将独立迁移的 `down_revision` 接到客户迁移链，把组织、会所、操作者 UUID 接到 S2-INFRA 的上下文。真实数据库和配置由宿主提供。

```sh
python -m pip install -r requirements.txt
export PG_BIN=/path/to/postgresql-16/bin
mkdir -p replay
PYTHONDONTWRITEBYTECODE=1 python local_postgres.py -m pytest -v -s -p no:cacheprovider --junitxml=replay/results.xml
```

| 验收 | 可复跑验证 |
| --- | --- |
| 迁移升级和回滚 | `upgrade head`、`downgrade -1`、重新 `upgrade head`、`alembic check`。降级确认两表和默认值函数已清理。 |
| 共享空间默认不计入 | PostgreSQL 直接插入四类共享空间并用 `RETURNING` 读布尔值，再检查两种非共享类型和手工覆盖。 |
| 会所内编号不可重复 | 楼层与空间各用相同会所重复写入一次，验证 SQLSTATE `23505` 和唯一约束名。另一会所同编号可写入。 |

结果附 `evidence/pg16.log` 和 `evidence/results.xml`。另外验证状态与设施回读、跨组织/会所引用失败和非法值约束。

## 数据接入与复核

运行命令前将 `PG_BIN` 换成本机实际目录，使用有权启动 PostgreSQL 的普通用户。需要安装 `en_US.UTF-8` 语言环境，或用 `SPACE_PG_LOCALE=C`。隔离脚本只在本次创建的空库运行迁移测试，结束后关库并清理。业务接入要执行 Alembic 迁移，单独运行 ORM 的 `create_all` 无法安装数据库触发器。部署前确认当前迁移头并备份已有数据。降级会移除本版本的两张表、相关索引、触发器和函数，需先导出业务数据并确认允许回退。

| 字段 | 存储与写入约定 |
| --- | --- |
| `code`、`name` | 两表均必填，上限分别为 40 和 120 个字符。编号按原值精确比较，唯一性覆盖同一会所的所有楼层。 |
| `id`、时间字段 | ORM 生成 UUID。直接写 SQL 时提供 UUID。创建时间和更新时间由数据库填入，应用按 UTC 读写。ORM 更新时自动设置更新时间，直接 SQL 更新需同步写入。 |
| `unit_type`、`status` | 必填，分别为 varchar(20) 和 varchar(16)，可选值见上表。 |
| `workstation_count`、`orientation` | 工位数默认 0，朝向可空，上限 24 个字符。 |
| `facilities`、`counts_for_occupancy` | 设施为 JSONB 对象。缺省或插入 NULL 的出租率标记由写入触发器填充，落库后不可为空。 |

执行 `python -m pytest tests/test_model_contract.py -q` 可离线检查 4 项模型与测试隔离约定。完整运行还含 11 项 PostgreSQL 用例，覆盖六类型同批 ORM 写入和刷新、直接写库、双向覆盖、跨楼重号、软删除留号、跨范围外键、精确面积及回退保留无关表。首轮结果在 `evidence/pg16.log`、`evidence/results.xml`，独立解包复跑结果以 `clean-` 开头。日志仅替换本机路径和主机名。

额外用 PostgreSQL COPY 导入全部六类，直接核对字段、主键和可空性。面积列排除 PostgreSQL 特殊值 NaN，避免污染汇总。并发测试使用两条独立连接同时写同一会所的楼层编码，一次成功，一次返回 23505。独立迁移的自动比对只管理本模块两张表，升级与回退时验证无关表保留。

# Make it mine 体验修复验收

本轮使用已缓存攻略和高德候选。6 个主线节点保持原攻略顺序。沿途体验从 10 个匹配增加至 15 个，其余 11 个收在攻略体验中，均不阻塞开始漫游。带中英文后缀或明确店型的候选需要街道地址与几何位置支持。13DE 的服饰店和咖啡店不能靠英文前缀区分。店名按已知官方英文名、地图名称、攻略名称的顺序显示，保留中文原名。

| 攻略地点 | 原状态 | 新状态 | 高德名称 |
|---|---|---|---|
| 大美术馆 | ambiguous | ambiguous | 未确定具体分店 |
| TEENIE WEENIE | verified | verified | TEENIE WEENIE (武康路概念店) |
| 武康大楼邮政所（P4） | verified | verified | 武康大楼邮政所 |
| 武康大楼（P5） | verified | verified | 武康大楼 |
| 宋庆龄故居 | ambiguous | ambiguous | 未确定具体分店 |
| 武康庭 | ambiguous | verified | 武康庭Ferguson Lane |
| 罗密欧阳台（P2） | verified | verified | 罗密欧阳台 |
| 13DE | ambiguous | ambiguous | 未确定具体分店 |
| wiggle wiggle（P8） | ambiguous | verified | wiggle wiggle上海旗舰店 |
| BM | ambiguous | ambiguous | 未确定具体分店 |
| 多抓鱼（P9）） | ambiguous | verified | 多抓鱼循环商店 |
| genzero（P16） | verified | verified | GENZERO |
| 青稚护手霜（P12） | ambiguous | ambiguous | 未确定具体分店 |
| salomon（P1） | ambiguous | ambiguous | 未确定具体分店 |
| SMFK | verified | verified | SMFK(安福店) |
| looknow（P15） | ambiguous | ambiguous | 未确定具体分店 |
| laylow | ambiguous | ambiguous | 未确定具体分店 |
| graf（P11） | ambiguous | ambiguous | 未确定具体分店 |
| 又喜（P13） | ambiguous | verified | 又喜商店(乌中路店) |
| 有蒂棵棵 | ambiguous | verified | UODYCOCO有蒂棵棵(乌鲁木齐中路店) |
| 集雅手作（P18） | ambiguous | ambiguous | 未确定具体分店 |
| Tagi（P17） | ambiguous | ambiguous | 未确定具体分店 |
| EL设计集成（P6） | verified | verified | EL设计集成 |
| 小小的花花世界（P10） | verified | verified | 小小的花花世界(五原路店) |
| Project 91（P7） | verified | verified | Project 91(五原路店) |
| 又又手作店（P14） | verified | verified | 又又手作店 |

## 浏览器与真实数据

- 同一模拟路线，以 20 倍速播放，途中把步速改到 7 km/h。没有点击手动发现。虚拟时间 310 秒、主线进度约 603 米时观察到 1 项推荐，接受、返回与继续主线通过。先前的 2036 米存档保存了主动发现关闭状态；页面按此状态提供开启入口。
- Smart Start 的浏览器测试注入权限拒绝、超时及有效坐标，验证重试和到首站的接入路线。该记录不是现场 GPS 验收。
- 浏览器对话连续三轮检查即时回显、重复厕所去重、预览和下一轮收起。实际地图和模型返回两个候选，追问“怎么走”预览最近结果，返回主线额外步行约 5.26 分钟。未知公共可进入性标注待确认。
- 三种模式均在中英文 1440、440、320 宽度检查。桌面断言行程在左、地图在右。旧两种模式另行通过生成流程回归。真实高德 SDK 容器加载成功，浏览器没有报告脚本错误。
- 本地截图位于 `.runtime/research`。修复前桌面图为 `before-mine-1440.png`，修复后为 `mine-real-1440.png`。三模式对照图按 `compare-modes-{en,zh}-{1440,440,320}.png` 命名。
- 未进行 iPhone 实机键盘、现场定位和实际步行体验验收。

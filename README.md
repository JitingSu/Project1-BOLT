# 基于 LLVM BOLT 的热点单块循环对齐优化

[设计文档](design.pdf) · [代码补丁](self-loop.patch) · [Docker 镜像](bolt-p1-image.tar.gz) · [实验结果](evidence/verified.csv)

本项目在 LLVM BOLT 中增加了默认关闭的 `-p1-self-loop` 选项。当一个基本块直接跳回自身，且执行次数占统计范围内基本块总执行次数的比例不低于 1% 时，`cap8` 在主线筛选的基础上把填充量限制在 8 字节以内，对齐边界仍为 16 字节。

在 20 个样例的 23 组输入中，9 组生成的代码发生变化。与关闭新选项的 `plain` 相比，5 组更快，2 组更慢，2 组结果不确定。耗时最多减少 5.70%（`shifted-06`），最多增加 4.00%（`shifted-01`）。Lua 和 SQLite 均未触发优化。

## 文件目录

```text
Project1-submission/
├── README.md                     项目说明和复现步骤
├── .gitignore                    排除本地可编辑稿和临时文件
├── .gitattributes                保留文件原始字节，避免自动转换换行符
├── design.pdf                    设计文档，含实验结果与局限性
├── self-loop.patch               对 Aligner.h 和 Aligner.cpp 的修改
├── bolt-p1-image.tar.gz          Linux x86-64 镜像，含两版 BOLT、负载和测试脚本
├── SHA256SUMS                    提交文件的 SHA-256 校验清单
├── evidence/                     实验数据与验证记录
│   ├── revision.txt              LLVM 主线提交及日期
│   ├── option-audit.txt          主线已有的对齐选项及对应源码位置
│   ├── padding.csv               64 组填充预实验
│   ├── dev.csv                   开发阶段的方案比较
│   ├── loop-final-results.zip    正式实验原始计时、布局、反汇编和运行记录
│   ├── audit.py                  读取原始归档并复算结果
│   ├── verified.csv              23 组输入的 cap8 与 plain 对照
│   ├── comparisons.csv           全部 266 项配对比较
│   ├── rewrite.csv               20 个样例的 BOLT 重写开销
│   ├── audit.log                 离线复算记录
│   ├── patch.log                 补丁应用、还原及 C++ 测试记录
│   ├── regression.log            真实 BOLT 的回归测试记录
│   ├── docker-reload.log         镜像重新导入后的快速验证记录
│   └── docker-verify.log         镜像内完整功能验证记录
├── tests/                        补丁与功能测试
│   ├── run.sh                    容器回归测试入口
│   ├── regression.py             检查选项、计数门槛、边界条件和程序输出
│   ├── check_patch.py            在临时目录应用并还原补丁
│   ├── policy.cpp                独立的 C++ 边界测试
│   └── upstream/bolt/            对应主线版本的两个原始文件
│       ├── include/bolt/Passes/Aligner.h
│       └── lib/Passes/Aligner.cpp
├── workloads/                    测试负载和复现脚本
│   ├── loops.c                   单块循环、分支循环和短循环
│   ├── sort.c                    排序负载
│   ├── task.lua                  Lua 负载
│   ├── fixtures.py               生成 shifted 和 mixmul 的不同布局
│   ├── build.sh                  实验时的构建脚本
│   ├── run.py                    预实验和训练数据采集脚本
│   ├── workloads.py              生成测试输入和运行参数
│   ├── reproduce.py              镜像内验证与计时的入口脚本
│   ├── stats.py                  配对统计与区间计算
│   ├── manifest.json             工具、程序、代码段和输出的校验信息
│   └── orders.json               各样例参与计时的配置列表
└── notices/                      第三方许可
    ├── llvm-LICENSE.txt          LLVM 与 BOLT 共用的许可全文
    └── lua.txt                   Lua 许可
```

## 1　导入镜像与验证

在仓库根目录执行下列命令。建议使用 Linux x86-64、Docker 和 Bash。镜像已包含主线版和实验版 `llvm-bolt`、测试程序、训练 profile 与脚本。导入后可离线运行，无需重新编译 LLVM 或采集 profile。

```bash
sha256sum -c SHA256SUMS
docker load -i bolt-p1-image.tar.gz
docker run --rm --network none --platform linux/amd64 bolt-p1:cap8-1016383 smoke
docker run --rm --network none --platform linux/amd64 bolt-p1:cap8-1016383 verify
bash tests/run.sh
```

macOS 使用 `shasum -a 256 -c SHA256SUMS` 替代第一行。容器需要能在 `/tmp` 执行重写后的程序。模拟环境可用于功能验证，性能测量应在原生 x86-64 Linux 服务器上进行。

| 命令 | 成功标志 | 检查内容 |
| --- | --- | --- |
| `smoke` | `PASS smoke` | 检查 tight、lua、shifted-01 和 shifted-02 的代表配置和 tiny 输出 |
| `verify` | `PASS verify` | 对 20 个样例执行 164 次重写，核对代码段的地址、大小、哈希和 43 组输入的程序输出 |
| `bash tests/run.sh` | `PASS regression` | 检查默认行为、筛选门槛、禁用条件、诊断信息和输出 |

镜像工作目录为 `/opt/p1`。主线版和实验版工具分别位于 `baseline/llvm-bolt` 与 `patched/llvm-bolt`。每个样例使用 `cases/<样例>/original` 和 `cases/<样例>/prof.fdata`。仓库中的 `workloads/reproduce.py` 供查阅，运行时使用镜像内的脚本和文件。

## 2　复算正式实验数据

仅复核原始数据时，使用 Python 3.10 或更高版本即可，无需 Docker 或第三方 Python 包。

```bash
python3 -B evidence/audit.py evidence/loop-final-results.zip
```

出现 `PASS audit` 表示已核对 6,075 次正式计时、266 项配对比较、43 组输出和 240 次重写耗时。脚本会重新生成 [主对照](evidence/verified.csv)、[全部对照](evidence/comparisons.csv) 和 [重写开销](evidence/rewrite.csv)。[填充预实验](evidence/padding.csv) 和 [开发实验](evidence/dev.csv) 单独保存，未计入正式结果。

## 3　重新测量运行时间

导入镜像后，可分别运行一组加速样例和一组变慢的样例。去掉 `--case` 及其参数可测量全部样例。容器默认使用可用 CPU 中编号最小的一个，可通过 Docker 的 `--cpuset-cpus` 指定。

```bash
docker run --rm --network none --platform linux/amd64 bolt-p1:cap8-1016383 bench --case tight
docker run --rm --network none --platform linux/amd64 bolt-p1:cap8-1016383 bench --case shifted-01
```

每组预热 2 轮，正式测量 25 轮。输出中的 `TIMES` 以纳秒为单位。`MEDIAN_95` 依次给出配对耗时降幅的中位数和 95% 区间的上下限，单位为百分比。正值表示 cap8 更快。正式轮数以原始归档 `plan.json` 顶层的 `rounds=25` 为准，`version.rounds=10` 是开发阶段的记录。

## 4　主线版本与补丁检查

实验基于 2026 年 12 月 14 日的 [LLVM 主线提交 `1016383938215e2820a8d123933ed296664e5729`](https://github.com/llvm/llvm-project/commit/1016383938215e2820a8d123933ed296664e5729)。可查阅[主线选项](evidence/option-audit.txt)和[修改前的源码](tests/upstream/bolt/)。

下表前三种配置均以 `-align-blocks -block-alignment=16` 为基础。

| 配置 | 选项 | 含义 |
| --- | --- | --- |
| `plain` | 省略新增选项或指定 `-p1-self-loop=off` | 保留主线对齐规则 |
| `cap8` | `-p1-self-loop=cap8` | 对选中的块最多填充 8 字节 |
| `skip` | `-p1-self-loop=skip` | 跳过选中块的本次对齐请求 |
| `off` | `-align-blocks=false` | 全局关闭基本块对齐 |

另加 `-p1-self-loop-report` 可输出计数门槛和选中块的信息。正式计时关闭此选项。

以下两条命令任选其一。第一条用 Git 在临时目录应用并还原补丁。第二条还会使用 C++17 编译器，提取补丁中的函数体，测试整数溢出、零计数、多块循环和填充上限等边界条件。

```bash
python3 -B tests/check_patch.py
python3 -B tests/check_patch.py --cpp
```

如有上述提交的完整 LLVM 源码，可将 `LLVM_SRC` 设为源码根目录，并从本仓库根目录检查补丁。

```bash
git -C "$LLVM_SRC" rev-parse HEAD
git -C "$LLVM_SRC" apply --check "$PWD/self-loop.patch"
```

原构建使用 Release、`LLVM_ENABLE_PROJECTS=bolt`、`LLVM_TARGETS_TO_BUILD=X86`、`LLVM_ENABLE_ASSERTIONS=ON` 和 `BOLT_ENABLE_RUNTIME=ON`。历史脚本 `workloads/build.sh` 会拉取运行时的主线，重建固定版本时应使用上述提交的独立工作副本。重新编译可能改变二进制哈希。测试覆盖独立函数和容器集成，未运行完整 LLVM lit 套件。

## 5　第三方组件

实验负载使用 Lua 5.4.8 和 SQLite 3.50.4，下载校验值见 [build.sh](workloads/build.sh)。[LLVM 与 BOLT 许可](notices/llvm-LICENSE.txt)及 [Lua 许可](notices/lua.txt) 随仓库提供。基础系统的许可文件保留在镜像内。

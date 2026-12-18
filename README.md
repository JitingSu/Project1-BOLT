# 基于 LLVM BOLT 的热点单块循环对齐优化

本项目在 LLVM BOLT 中增加了默认关闭的 `-p1-self-loop` 选项。当一个基本块直接跳回自身，且执行次数占统计范围内基本块总执行次数的比例不低于 1% 时，`cap8` 在主线筛选的基础上把填充量限制在 8 字节以内，对齐边界仍为 16 字节。

在 20 个样例的 23 组输入中，9 组生成的代码发生变化。与关闭新选项的 `plain` 相比，5 组更快，2 组更慢，2 组结果不确定。耗时最多减少 5.70%（`shifted-06`），最多增加 4.00%（`shifted-01`）。Lua 和 SQLite 均未触发优化。

## 文件目录

| 文件或目录 | 用途 |
| --- | --- |
| [`self-loop.patch`](self-loop.patch) | **代码补丁（patch）**，修改 BOLT 的基本块对齐逻辑 |
| [`bolt-p1-image.tar.gz`](bolt-p1-image.tar.gz) | **Docker 镜像**，内含两版 `llvm-bolt`、测试负载和运行脚本 |
| [`design.pdf`](design.pdf) | **设计文档**，介绍问题、优化设计、实现细节、实验验证和局限性 |
| [`evidence/`](evidence/) | 原始实验数据、结果表和离线复算脚本 |
| [`tests/`](tests/) | 补丁检查、边界测试和容器回归测试 |
| [`workloads/`](workloads/) | 测试负载源码、运行脚本和复算所需的校验信息 |
| [`notices/`](notices/) | LLVM、BOLT 和 Lua 的许可文本 |

## 1　导入镜像与验证

建议使用 Linux x86-64、Docker 和 Bash。只运行 `smoke`、`verify` 或 `bench` 时，导入镜像即可离线运行，无需挂载仓库目录。若要校验全部文件并执行回归测试，请在完整仓库的根目录执行以下命令。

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

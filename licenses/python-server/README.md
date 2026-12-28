# Python 下载服务新增依赖

仅由 `api/requirements.txt` 安装在服务端，不打入桌面端或小程序。版本与 wheel 中随附的许可证如下，源码未修改。

| 包 | 版本 | 许可证 | 来源 |
| --- | --- | --- | --- |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause（按 Apache-2.0 使用） | https://pypi.org/project/cryptography/51.0.1/ |
| cffi | 2.1.1 | MIT-0 | https://pypi.org/project/cffi/2.1.1/ |
| pycparser | 3.12 | BSD-3-Clause | https://pypi.org/project/pycparser/3.12/ |
| websockets | 15.0.1 | BSD-3-Clause | https://pypi.org/project/websockets/15.0.1/ |

许可证原文位于对应子目录，来自隔离 Python 环境安装的发行包 `.dist-info/licenses/`。cryptography 官方 wheel 包含 OpenSSL，其 Apache-2.0 许可适用；未将这些二进制复制进仓库。

按项目要求尝试执行 `python3 scripts/gen-licenses.py`，本机没有 Cargo，现有 Rust/npm/Android 生成器无法运行；该生成器本身也不处理独立 Python 服务。本次单独记录新增 Python 依赖，没有改动既有桌面/手机依赖清单。

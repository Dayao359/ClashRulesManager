<p align="center">
  <img src=".github/readme/logo.svg" width="76" height="76" alt="Clash Rules Manager">
</p>

<h1 align="center">Clash Rules Manager</h1>

<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a></p>

<p align="center">
  <strong>一处改规则，多台设备自动同步。</strong><br>
  在网页上管理 Mihomo 分流规则，每台设备保留自己的节点、DNS 和 TUN 设置。
</p>

<p align="center">
  <a href="#本机试用"><img src=".github/readme/python.svg" alt="Python 3.13"></a>
  <a href="backend/requirements.txt"><img src=".github/readme/django.svg" alt="Django 5.2"></a>
  <a href="deploy/README.md"><img src=".github/readme/compose.svg" alt="Docker Compose"></a>
  <a href="LICENSE"><img src=".github/readme/license.svg" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#本机试用">本机试用</a> · <a href="deploy/README.md">自部署指南</a> · <a href="#设备接入">设备接入</a> · <a href="V2.md">V2 策略组调度</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/readme/desktop-dark.png">
    <img src=".github/readme/desktop.png" width="100%" alt="分流规则后台，按域名和网段查看命中的策略组、启用状态和组内顺序">
  </picture>
</p>

## 一条规则怎么用到三台设备上

在手机上给 `docs.example.org` 添加一条域名后缀规则，选中 GitHub 组。保存后，输入 `api.docs.example.org` 确认它命中了这条规则。订阅了这个组的电脑、手机和服务器会各自拉取更新，仍然可以选用不同的节点。

<p align="center">
  <img src=".github/readme/edit.png" width="31%" alt="将 docs.example.org 的域名后缀规则分配给 GitHub 组">
  <img src=".github/readme/preview.png" width="31%" alt="预览 api.docs.example.org，首个命中为 GitHub">
  <img src=".github/readme/devices.png" width="31%" alt="查看办公电脑的授权状态和最近请求时间">
</p>
<p align="center"><sub>手机网页版 · 编辑规则 / 匹配预览 / 接入设备（示例数据）</sub></p>

## 选择同步方式

| 你想做什么 | 从哪里开始 | 设备如何更新 |
| --- | --- | --- |
| 给现有策略组增删域名和网段 | [V1 规则管理](#设备接入) | Mihomo 通过 `rule-providers` 定时拉取，默认每 5 分钟检查一次 |
| 给部分设备添加策略组，调整组名或顺序 | [V2 策略组调度](V2.md) | 本机工具拉取清单，合并并校验候选 YAML，再由客户端加载 |

> 第一次使用，建议先接入一台测试设备。V1 和 V2 的数据库、管理员和设备凭据各自独立。V2 目前提供调度预览和配置生成，自动热加载取决于客户端。

## 本机试用

准备 Python 3.13，在源码根目录执行以下命令。

**Windows · PowerShell**

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\Start.cmd
```

**Linux / macOS**

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python backend/manage.py local
```

1. 打开[本机后台](http://127.0.0.1:8765/)，按提示创建管理员。初始库有 9 个默认策略组，规则和设备列表为空。
2. 在「分流规则」里添加 `docs.example.org`，选择「域名后缀」和 GitHub 组，启用并保存。
3. 点「匹配预览」，输入 `api.docs.example.org`。看到「首个命中 · GitHub」就完成了第一次验证。

本机服务只监听回环地址，按 Ctrl+C 停止。需要试用 V2 时，Windows 用户可运行 `StartV2.cmd`，其他系统见 [V2 本机试用](V2.md#在本机试用)。

## 用 Docker 自部署

要让其他设备访问后台，先准备一个它们都能访问的 HTTPS 域名。手机上的 `127.0.0.1` 指向手机自身。以下命令适用于首次安装的 Linux 主机，需有 Docker Compose 和支持 HTTPS 的反向代理。

```sh
test -f .env || cp .env.example .env
# 编辑 .env，设置 CRM_PUBLIC_URL 为自己的 HTTPS 根地址
sudo install -d -m 700 -o 10001 -g 10001 ./data/docker-v1
docker compose --env-file .env up -d --build --wait
docker compose --env-file .env exec app python manage.py createsuperuser
```

应用默认绑定宿主机 `127.0.0.1:8765`。按[自部署指南](deploy/README.md)配置反向代理、检查登录页和下载权限。V2 可用单独的 Compose 文件启动。

## 设备接入

1. **分配规则。** 在「接入设备」里为每台设备单独签发凭据，选择要同步的组。把平台的策略组映射到客户端已有的组名。脚本和 YAML 中的凭据只展示一次，请妥善保存。
2. **备份配置。** Clash Verge 用户可选「接入 Windows」，将生成的逻辑合并到「订阅 → 全局扩展脚本」，保留一个 `main` 入口。其他支持鉴权请求头的 Mihomo 客户端可合并生成的 `rule-providers` 和 `rules` 片段。保留本机例外，确保 `RULE-SET` 在兜底规则之前。
3. **核对命中。** 检查原有兜底出口，验证配置后启用规则模式，手动刷新一次规则集。后台「最近请求」显示设备何时拉取，实际出口要在客户端查看新连接的命中记录。

后续在网页编辑规则即可。网络和设备休眠可能推迟更新。设备上的机场订阅单独维护，平台无需保存节点密码、订阅地址或完整代理配置。

## 数据和恢复

- V1 本机数据保存在 `data/`，V2 本机预览保存在 `data/v2-preview/`。数据库和密钥请分别备份。
- 在已激活的虚拟环境执行 `python backend/manage.py backup` 可生成 V1 数据库快照。容器备份见[备份和更新](deploy/README.md#备份和更新)。
- 「规则版本」可恢复共享规则，操作会影响使用这些规则的设备。只想让一台设备退出时，恢复它自己的客户端备份并停用对应授权。已下载的规则可能仍在缓存中。

## 开发入口

| 想了解什么 | 从哪里看 |
| --- | --- |
| 匹配预览、规则发布与版本恢复 | [规则管理](backend/routing/) |
| Clash Verge 如何合并本机规则 | [扩展脚本](backend/routing/verge.js) |
| 策略组如何分配到设备 | [V2 调度](backend/dispatch/layouts.py) |
| 如何把清单合并进本机 YAML | [合并逻辑](backend/dispatch/merge.py) · [同步程序](backend/dispatch/sync.py) |
| 数据库、域名和容器设置 | [环境变量示例](.env.example) · [部署目录](deploy/) |

## 贡献与验证

Windows 使用 `.\Test.ps1` 和 `.\TestV2.ps1`。安装 Node.js 可验证 Verge 脚本。需要使用独立 Mihomo 内核做回环测试时，将下面的路径换成本机可执行文件。

```powershell
.\Test.ps1 -Mihomo 'C:\Tools\mihomo.exe'
.\TestV2.ps1 -Mihomo 'C:\Tools\mihomo.exe'
```

Linux 和 macOS 用户激活虚拟环境后可运行 `python backend/manage.py test routing.tests` 和 `DJANGO_SETTINGS_MODULE=config.v2 python backend/manage.py test dispatch.tests`。缺少外部工具时相关集成测试会跳过。

请用示例域名复现问题。提交日志或截图前，按[敏感信息说明](SECURITY.md)移除设备凭据、订阅链接和真实配置。

## 许可

[MIT](LICENSE) · [第三方许可](THIRD_PARTY_NOTICES.md)

源码包包含通用管理后台、Verge 扩展脚本生成器和 V2 调度工具。客户端和代理内核需自行安装。特定设备的热加载脚本及手机专用配置模板未随包提供。

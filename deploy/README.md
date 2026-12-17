# 使用 Docker Compose 部署

此示例面向 Linux 主机，使用 Docker Compose、本机 Nginx 反向代理和已有的 HTTPS 证书。应用仅映射到宿主机回环地址。Nginx 如果也在容器中，请改用受限的容器网络并相应调整上游地址。

| 服务 | Compose 文件 | 回环端口 | 管理入口 | 数据目录 |
| --- | --- | --- | --- | --- |
| V1 规则服务 | `compose.yml` | 8765 | `/admin/` | `data/docker-v1/` |
| V2 调度服务 | `deploy/v2/compose.yml` | 8876 | `/v2/` | `data/docker-v2/` |

两个服务可独立构建。首次建议先部署 V1。各服务分别创建管理员。根目录的 `.env` 由 Compose 读取，容器只接收站点根地址。

## 1. 准备站点

在项目根目录执行下列命令。如果已有 `.env`，保留现有文件并检查配置。

```sh
test -f .env || cp .env.example .env
```

编辑 `.env`，将 `CRM_PUBLIC_URL` 设置为用户实际访问的 HTTPS 根地址，例如 `https://rules.example.com`。非标准端口应写入该地址，不要添加路径、账号或查询参数。先检查两版监听端口与现有服务是否冲突。

## 2. 启动 V1

示例为首次安装。容器进程使用 UID 和 GID 10001。已有数据时先备份，在确认原有权限后再处理目录。

```sh
sudo install -d -m 700 -o 10001 -g 10001 ./data/docker-v1
docker compose --env-file .env config --quiet
docker compose --env-file .env up -d --build --wait
docker compose --env-file .env exec app python manage.py createsuperuser
```

容器启动时自动迁移数据库。容器没有本机预览版的首次注册入口。凭据在终端按提示交互输入。

## 3. 按需启动 V2

```sh
sudo install -d -m 700 -o 10001 -g 10001 ./data/docker-v2
docker compose --env-file .env -f deploy/v2/compose.yml config --quiet
docker compose --env-file .env -f deploy/v2/compose.yml up -d --build --wait
docker compose --env-file .env -f deploy/v2/compose.yml exec app python manage.py createsuperuser
```

## 4. 配置反向代理

1. 以 [rules.conf](rules.conf) 为示例，将站点名称、证书位置和监听端口调整为实际值。`limit_req_zone` 放在 Nginx 的 `http` 块中。保留 `Host` 和 `Authorization` 请求头转发，禁止共享缓存。
2. 若开启 V2，将 [location.conf](v2/location.conf) 作为片段放入同一 `server` 块，使用示例中的 `include` 或复制片段二选一。仅部署 V2 时移除 V1 的管理入口和代理位置，在其他路径返回 404。
3. 运行 `sudo nginx -t`。检查通过后用现有服务管理方式平滑重载。先访问登录页，核对 TLS 及静态资源。匿名访问 `/rules/google.yaml` 或已启用的 `/v2/manifest.json` 应返回 401。
4. 用一台测试设备验证规则更新、命中及停用后的下载限制，再逐步接入其他设备。

## 备份和更新

```sh
docker compose --env-file .env exec app python manage.py backup
docker compose --env-file .env -f deploy/v2/compose.yml exec app python manage.py backup
```

只执行已启用服务的命令。快照位于对应数据目录下的 `backups/`。另行安全保存 `django.secret` 和站点配置，避免将其上传到仓库。更新前将快照复制到独立存储，验证能恢复后再部署。恢复时先停止对应服务，保留原库和密钥的副本，在隔离目录核对数据库版本和文件权限，避免覆盖其他版本的数据。

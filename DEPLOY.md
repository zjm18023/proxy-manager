# 宝塔生产部署（离线镜像包）

固定目录：`/www/wwwroot/proxy-manager`。管理页面统一使用域名 HTTPS，Docker 与 Compose 已安装。

## 1. 版本与文件

- 每次打包、首次部署、升级都指定三段或四段数字版本号，例如 `1.0.0` 或 `1.0.0.1`；不自动递增，不使用 `latest` 或 `local`。
- 压缩包名、镜像标签、包内 `VERSION`、`.env` 的 `APP_VERSION` 必须一致。
- 同版本产物不覆盖；程序或页面有变化时使用新版本号。
- 本文命令按 `linux/amd64` 编写，服务器 `uname -m` 应为 `x86_64`。ARM 服务器使用对应 `linux/arm64` 包。

以 `1.0.0` 为例，本机只上传这两个文件：

```text
E:\kaifa_demo\proxy-manager\dist\1.0.0\proxy-manager-1.0.0-linux-amd64.zip
E:\kaifa_demo\proxy-manager\dist\1.0.0\proxy-manager-1.0.0-linux-amd64.zip.sha256
```

包内包含完整镜像 TAR、`compose.yaml`、`.env.example`、`VERSION`、`BUILD_INFO.json`、`SHA256SUMS`、本文和源码存档。运行数据固定保存在主目录的 `data`，备份保存在 `backups`，解压文件保存在 `releases/版本号`。

## 2. 以后直接发送的提示词

### 首次部署打包

```text
请读取并严格按照 E:\kaifa_demo\proxy-manager\DEPLOY.md 操作。
本次是首次生产部署，发布版本：1.0.0，服务器架构：linux/amd64。
请在本机基于当前工作区重新制作完整离线镜像，镜像标签为 proxy-manager:1.0.0，完成必要校验后生成生产上传包。
使用 scripts\package_deploy.py，显式传入 --version 和 --image；同版本产物已存在时不要覆盖。
不打包本机订阅、密码、.env、data 或 Windows 内核；服务器不执行在线构建和拉取。
最终只给我两个上传文件的路径、实际验证结果，以及按本次版本填写好的首次部署命令和域名 HTTPS 配置步骤。
```

### 升级打包

```text
请读取并严格按照 E:\kaifa_demo\proxy-manager\DEPLOY.md 操作。
本次是生产升级，当前生产版本：1.0.0，目标版本：1.0.1，服务器架构：linux/amd64。
请在本机基于当前工作区重新制作完整离线镜像，镜像标签为 proxy-manager:1.0.1，完成必要校验后生成生产上传包。
使用 scripts\package_deploy.py，显式传入 --version 和 --image；同版本产物已存在时不要覆盖，不得只改旧包文件名或重打旧镜像标签。
保留生产环境 data、端口、代理认证、域名和 HTTPS 设置；服务器导入新镜像后，备份当前镜像、配置和数据，再切换版本，失败时使用备份回退。
最终只给我两个上传文件的路径、实际验证结果，以及按本次版本填写好的升级、验证和回退命令。
```

每次发送前，修改提示词中的版本号和架构。未提供版本号时先补齐版本号，不生成发布包。

### 打包执行约定

1. 读取当前源码和部署配置，保留工作区已有改动。
2. 在本机制作指定平台、指定标签的完整镜像。可运行 Docker 时使用项目 `Dockerfile` 构建并导出；本机没有 Linux 容器环境时，使用成熟镜像工具组装并校验，不修改系统虚拟化配置。
3. 核对当前程序与页面、Linux 内核、目标平台依赖、权限和镜像标签。可以运行容器时验证管理接口与内核版本；无法实跑时明确标注，不声称通过启动验证。
4. 运行打包入口，例如 Windows CMD：

   ```bat
   cd /d E:\kaifa_demo\proxy-manager
   python scripts\package_deploy.py --version 1.0.0 --image dist\proxy-manager-1.0.0-linux-amd64.tar
   ```

5. 检查 ZIP、内外两层 SHA256、`BUILD_INFO.json` 和版本一致性，交付 `dist\版本号\` 下的 ZIP 与校验文件。

## 3. 首次部署

### 3.1 上传

宝塔 → 文件，创建并打开 `/www/wwwroot/proxy-manager`，上传本次版本的 ZIP 和 `.zip.sha256`。

### 3.2 校验、导入并启动

下面整块在宝塔终端执行。将 `VERSION` 改成本次版本；首次部署要求主目录尚无 `.env`，已有部署使用第 5 节。

```bash
(
    set -e
    VERSION=1.0.0
    cd /www/wwwroot/proxy-manager
    test "$(uname -m)" = x86_64
    test ! -f .env
    PACKAGE="proxy-manager-$VERSION-linux-amd64"
    sha256sum -c "$PACKAGE.zip.sha256"
    test ! -e "releases/$VERSION"
    mkdir -p "releases/$VERSION"
    unzip -q "$PACKAGE.zip" -d "releases/$VERSION"
    (cd "releases/$VERSION"; sha256sum -c SHA256SUMS; test "$(cat VERSION)" = "$VERSION")
    docker image load -i "releases/$VERSION/$PACKAGE.tar"
    cp "releases/$VERSION/compose.yaml" compose.yaml
    cp "releases/$VERSION/.env.example" .env
    chmod 600 .env
    mkdir -p data
    chown -R 10001:10001 data
    chmod 700 data
    docker compose config --quiet
    test "$(docker compose config --images)" = "proxy-manager:$VERSION"
    docker compose up -d --no-build --pull never
    docker compose ps
    curl --retry 10 --retry-connrefused --retry-delay 2 -fsS http://127.0.0.1:8787/api/auth
)
```

默认管理端口 `8787`，代理端口 `7891`。需要更换时修改 `.env` 的 `MANAGER_PORT`、`PROXY_PORT`，后文地址同步替换。

首次接口返回 `initialized: false`，继续配置域名后设置管理密码。

## 4. 域名与 HTTPS

本节命令在 **宝塔 → 终端（Linux）** 执行。宿主机 Nginx 负责 HTTPS，容器提供 HTTP 管理服务。

### 4.1 设置反向代理并应用可信地址

1. 将自己的域名 A 记录解析到服务器 IP `47.108.174.16`，安全组和防火墙放行 TCP `80`、`443`。
2. 宝塔 → 网站 → 反向代理 → 添加反代。域名填自己的域名，目标填 `http://127.0.0.1:8787`，路径 `/`，发送域名 `$http_host`。
3. 站点 → SSL，申请证书并开启强制 HTTPS。
4. 在现有反代规则中核对下面三项。宝塔已生成的 `location /` 或 `location ^~ /` 包含这些内容时，保留原配置即可。缺少时只在原块内补齐或修改对应指令，保留其余配置；**不要再添加第二个处理 `/` 的 location**。反代规则若通过 `include` 引入，编辑实际被引入的规则：

```nginx
proxy_pass http://127.0.0.1:8787;
proxy_set_header Host $http_host;
proxy_set_header X-Forwarded-Proto $scheme;
```

5. 查询正在运行的容器所属网络和网关，不预设 Docker 网络名称：

```bash
docker inspect proxy-manager --format '{{range $name, $network := .NetworkSettings.Networks}}{{println $name $network.Gateway}}{{end}}'
```

将宿主机反代连接所经网络的实际网关加入主目录 `/www/wwwroot/proxy-manager/.env` 的 `FORWARDED_ALLOW_IPS`。默认单网络部署会输出一行，例如 `proxy-manager_default 172.18.0.1`，此时填写：

```dotenv
FORWARDED_ALLOW_IPS=127.0.0.1,172.18.0.1
```

`172.18.0.1` 只是示例，使用实际结果。若存在多个网络或后续检查仍失败，按第 7.2 节确认连接来源。Uvicorn 只接受可信来源的转发头；Nginx 传入 HTTPS 信息、管理服务信任转发来源，两项都生效后才能正确识别 HTTPS。[Uvicorn 官方说明](https://uvicorn.dev/settings/#http)

6. 应用并检查配置。修改 `.env` 后执行 `up`，只点击“重启容器”不会重新加载 Compose 中的变量：

```bash
cd /www/wwwroot/proxy-manager
docker compose config --quiet
docker compose up -d --no-build --pull never
docker inspect proxy-manager --format '{{json .Config.Cmd}}'
/www/server/nginx/sbin/nginx -t && /www/server/nginx/sbin/nginx -s reload
```

启动参数应包含 `--proxy-headers`、`--forwarded-allow-ips` 和刚填写的实际地址。若仍只有 `python run.py` 或地址不符，先按第 7.2 节处理。

### 4.2 验证 HTTPS 下可以提交

`/api/auth` 返回 200、容器显示 `healthy`，只说明查询接口可用。设置密码、登录和保存设置还会检查请求来源，必须再验证一次 HTTPS 提交。

将下面的 `https://你的域名` 替换为浏览器实际访问的 HTTPS 地址，只填协议、域名及必要端口，不带末尾 `/` 和页面路径。整块执行：

```bash
MANAGER_ORIGIN='https://你的域名'
curl -sS -i "$MANAGER_ORIGIN/api/login" \
    -H "Origin: $MANAGER_ORIGIN" \
    -H 'Content-Type: application/json' \
    --data '{}'
```

**预期 HTTP 422，提示“请填写管理密码”**：空请求已通过来源校验，只因没有填写密码被拒绝，不会初始化或修改密码。HTTP 403 并提示“请从管理页面内进行操作”或“当前访问地址校验未通过”时，按第 7.2 节排查。若返回重定向、证书错误或 HTML 页面，先核对访问域名、证书和反代目标。

检查通过后，浏览器打开同一个 HTTPS 地址，设置至少 10 位管理密码。管理端口保持绑定 `127.0.0.1`；若之前开放过公网 `8787`，恢复回环绑定并移除其公网放行规则。

## 5. 升级部署

### 5.1 上传、校验并导入新镜像

上传目标版本的 ZIP 和校验文件到主目录，整块执行：

```bash
(
    set -e
    VERSION=1.0.0.1
    cd /www/wwwroot/proxy-manager
    PACKAGE="proxy-manager-$VERSION-linux-amd64"
    sha256sum -c "$PACKAGE.zip.sha256"
    test ! -e "releases/$VERSION"
    mkdir -p "releases/$VERSION"
    unzip -q "$PACKAGE.zip" -d "releases/$VERSION"
    (cd "releases/$VERSION"; sha256sum -c SHA256SUMS; test "$(cat VERSION)" = "$VERSION")
    docker image load -i "releases/$VERSION/$PACKAGE.tar"
    docker image inspect "proxy-manager:$VERSION" --format '{{.Id}}'
)
```

### 5.2 备份当前镜像、配置和数据

整块执行，备份期间服务短暂停止：

```bash
(
    set -e
    VERSION=1.0.0.1
    cd /www/wwwroot/proxy-manager
    STAMP=$(date +%Y%m%d-%H%M%S)
    BACKUP="$PWD/backups/before-$VERSION-$STAMP"
    BACKUP_IMAGE="proxy-manager:backup-before-$VERSION-$STAMP"
    mkdir -p "$BACKUP"
    chmod 700 backups "$BACKUP"
    docker image tag "$(docker inspect proxy-manager --format '{{.Image}}')" "$BACKUP_IMAGE"
    printf '%s\n' "$BACKUP_IMAGE" > "$BACKUP/image-tag.txt"
    docker compose stop
    if tar -czf "$BACKUP/runtime.tar.gz" .env compose.yaml data; then
        chmod 600 "$BACKUP/runtime.tar.gz" "$BACKUP/image-tag.txt"
        docker compose start
        printf '备份目录：%s\n' "$BACKUP"
    else
        docker compose start
        exit 1
    fi
)
```

记下输出的备份目录，保留对应备份镜像。

### 5.3 指定新版本并启动

在宝塔文件管理编辑主目录 `.env`，只修改或新增本次版本：

```dotenv
APP_VERSION=1.0.0.1
```

保留现有端口、`FORWARDED_ALLOW_IPS`、`data`、站点和证书。

**仅旧版 `proxy-manager:local` 首次接入此流程时：** 备份后，将主目录 `compose.yaml` 的 `image` 改为下列内容，并删除 `build: .`；其余设置保留：

```yaml
image: "proxy-manager:${APP_VERSION:?请在 .env 中填写 APP_VERSION}"
```

然后整块执行：

```bash
(
    set -e
    VERSION=1.0.0.1
    cd /www/wwwroot/proxy-manager
    grep -Fxq "APP_VERSION=$VERSION" .env
    docker compose config --quiet
    test "$(docker compose config --images)" = "proxy-manager:$VERSION"
    docker compose up -d --no-build --pull never
    test "$(docker inspect proxy-manager --format '{{.Image}}')" = "$(docker image inspect "proxy-manager:$VERSION" --format '{{.Id}}')"
    docker compose ps
    curl --retry 10 --retry-connrefused --retry-delay 2 -fsS http://127.0.0.1:8787/api/auth
    docker compose exec -T proxy-manager /usr/local/bin/mihomo -v
)
```

按第 4.2 节再次验证 HTTPS 提交，再在浏览器按 Ctrl+F5，通过原域名登录，确认原密码、订阅和代理可用。容器约半分钟后应显示 `healthy`。

### 5.4 回退

把 `BACKUP` 改为第 5.2 节实际生成的目录，整块执行。配置和数据恢复到该备份时刻：

```bash
(
    set -e
    cd /www/wwwroot/proxy-manager
    BACKUP="$PWD/backups/before-1.0.1-20261205-153000"
    docker image inspect "$(cat "$BACKUP/image-tag.txt")" > /dev/null
    tar -tzf "$BACKUP/runtime.tar.gz" > /dev/null
    docker compose stop
    FAILED="$PWD/backups/failed-$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$FAILED"
    chmod 700 "$FAILED"
    mv data .env compose.yaml "$FAILED/"
    tar -xzf "$BACKUP/runtime.tar.gz" -C .
    docker image tag "$(cat "$BACKUP/image-tag.txt")" "$(docker compose config --images)"
    docker compose up -d --no-build --pull never --force-recreate
    docker compose ps
    curl --retry 10 --retry-connrefused --retry-delay 2 -fsS http://127.0.0.1:8787/api/auth
)
```

## 6. 代理设置与日常命令

管理页面导入订阅、检测节点后，在“连接设置 → 其他机器访问与认证”中开启允许连接，填写来源允许列表。服务器本机应用经过 Docker 转发，也需要此设置；允许列表加入实际 Docker 网关的 `/32` 地址。代理账号和密码可同时留空，供本机应用免认证使用；需要认证时，填写账号和至少 10 位代理密码。

服务器本机应用使用 `http://127.0.0.1:7891` 或 `socks5://127.0.0.1:7891`；账号密码留空时无需额外认证。仅在页面设置了代理认证时，应用才需要携带对应账号密码。

以下命令先进入 `/www/wwwroot/proxy-manager`：

| 操作 | 命令 |
| --- | --- |
| 查看版本 | `docker inspect proxy-manager --format '{{.Config.Image}}'` |
| 查看状态 | `docker compose ps` |
| 查看日志 | `docker compose logs --tail=100 proxy-manager` |
| 停止 / 启动 | `docker compose stop` / `docker compose start` |
| 重启 | `docker compose restart` |

## 7. 域名访问与保存失败排查

### 7.1 宝塔保存 Nginx 配置提示 duplicate location "/"

同一个 server 中重复定义了处理 `/` 的 location；`location /` 与 `location ^~ /` 也不能重复定义同一个前缀。保留宝塔原有反代块，撤销后来重复添加的整块配置，按第 4.1 节只核对原块中的指令。还需检查站点 `include` 引入的反代规则是否已有相同定义。

保存校验通过后再重载 Nginx，证书和原有其他规则保留。

### 7.2 设置密码或保存时提示“请从管理页面内进行操作”

新版提示为“当前访问地址校验未通过，请重新打开管理页面；若仍无法操作，请联系管理员检查域名和 HTTPS 配置”。该提示表示浏览器提交的来源与服务识别的地址不一致，不能仅凭它认定是哪一项漏配。常见情况是浏览器使用 HTTPS，但服务仍识别为 HTTP，也可能是转发后的域名或端口不一致。

**第一步：核对正在运行的配置。** 在宝塔终端执行，仅读取可信地址和启动参数：

```bash
cd /www/wwwroot/proxy-manager
grep '^FORWARDED_ALLOW_IPS=' .env
docker inspect proxy-manager --format '{{json .Config.Cmd}}'
docker inspect proxy-manager --format '{{range $name, $network := .NetworkSettings.Networks}}{{println $name $network.Gateway}}{{end}}'
```

主目录 `.env` 的值必须出现在运行参数的 `--forwarded-allow-ips` 后面。只编辑 `releases/版本号/.env.example`、只修改文件后重启旧容器，或 Compose 没有引用这个变量，都不会使该值生效。

如果运行参数仍为 `python run.py`，或缺少可信代理参数，在**当前主目录 `compose.yaml` 的 `services.proxy-manager` 下**新增或修正以下 `command`；保留现有 `image`、`ports`、`volumes` 等设置：

```yaml
    command:
      - python
      - -m
      - uvicorn
      - proxy_manager.app:create_app
      - --factory
      - --host
      - 0.0.0.0
      - --port
      - "8787"
      - --proxy-headers
      - --forwarded-allow-ips
      - "${FORWARDED_ALLOW_IPS:-127.0.0.1}"
```

这与上传包的部署配置一致，可以对现有镜像应用，无需为此重新制作镜像。然后执行并重新核对实际启动参数：

```bash
docker compose config --quiet
docker compose up -d --no-build --pull never
docker inspect proxy-manager --format '{{json .Config.Cmd}}'
```

旧镜像直接执行 `run.py` 时，可信代理固定为 `127.0.0.1`。修复后的 `run.py` 会读取进程环境变量 `FORWARDED_ALLOW_IPS`，默认仍为 `127.0.0.1`；仅在磁盘上创建 `.env` 不会自动把它加载进 Python 进程。生产部署统一沿用上面的 Compose 启动参数。

**第二步：检查宿主机到容器的 HTTPS 转发信任。** 以下请求使用临时测试域名作为请求头，不查询它的 DNS，也不包含密码。管理端口若不是 8787，替换对应端口：

```bash
curl -sS -i http://127.0.0.1:8787/api/login \
    -H 'Host: proxy-check.invalid' \
    -H 'Origin: https://proxy-check.invalid' \
    -H 'X-Forwarded-Proto: https' \
    -H 'Content-Type: application/json' \
    --data '{}'
```

**第三步：执行第 4.2 节的实际 HTTPS 域名检查，对照结果处理。**

| 宿主机空请求 | HTTPS 域名空请求 | 处理 |
| --- | --- | --- |
| 403 | 403 | 优先检查启动参数、可信代理地址和实际连接来源；来源校验仍未通过 |
| 422 | 403 | 宿主机转发信任已通过，检查实际域名对应的 Nginx 规则是否保留 Host 并传递正确的 HTTPS 协议；有额外代理时同时核对其转发设置 |
| 422 | 422 | 两条检查路径已通过来源校验；浏览器使用检查时相同的协议、域名和端口重新打开，再提交 |
| 403 | 422 | 实际 HTTPS 域名路径已通过，直接回环检查与实际代理来源不同；保留实际有效配置，按 HTTPS 地址访问 |
| 连接失败、502 或其他响应 | 任意 | 先核对容器状态、宿主机端口和反代目标，不能按来源校验失败处理 |

若启动参数已正确、宿主机空请求仍为 403，立即查看这次请求对应的日志行，确认实际连接来源；自定义网络下不能只凭示例网关推定来源：

```bash
docker compose logs --tail=50 proxy-manager
```

确认该地址确实来自宿主机反代后，将其加入 `FORWARDED_ALLOW_IPS`，执行 `docker compose up -d --no-build --pull never` 并重新检查。可信地址使用确认后的具体 IP，保留来源校验。

排查访问配置时保留当前 `data`、管理密码和订阅；这些设置不需要重新初始化。若仍失败，记录浏览器访问地址、以上运行参数和两次空请求的状态码，以此定位实际生效的代理链路。

# CS2 配置备份助手

一个只在本地运行的 CS2 配置备份 / 迁移工具。它会自动找出 Steam、CS2、5E 对战平台和完美平台相关的 cfg 文件，打包成可移植的 zip；换电脑后可以直接恢复。

项目位置：`D:\Software\CS2CfgBackup`

## 为什么需要单独识别平台

CS2 的配置并不只在一个目录里：

| 来源 | 典型位置 | 说明 |
| --- | --- | --- |
| 游戏 cfg | `...\Counter-Strike Global Offensive\game\csgo\cfg` | `autoexec.cfg`、5E / 完美平台注入的 cfg、部分平台配置 |
| Steam 账号 cfg | `Steam\userdata\<账号ID>\730\local\cfg`、`remote\cfg` | 键位、convars、云同步配置 |
| 5E 平台 | `%APPDATA%\5E对战平台\cfg` | 5E 自己的用户配置，例如 `5e_user_cfg_<SteamID64>.cfg` |
| 完美平台 | CS2 游戏 cfg 中的 `pwa_userconfig*` / `pwa_keybind*` | 完美平台通常不把配置放在独立目录 |

程序会按来源和平台分别标记，不会把 5E / 完美平台的配置误当成普通 CS2 配置。

## 主要功能

- 自动检测 Steam 根目录、所有 Steam 库、CS2 安装位置和 `userdata` 账号。
- 同时扫描游戏 cfg、Steam 账号 cfg、5E 平台 cfg、完美平台 cfg。
- 按平台筛选：`CS2`、`Steam 账号`、`5E`、`完美平台`。
- 按用途分类：
  - **推荐备份**：`autoexec.cfg`、键位、convars、平台配置等，默认选中。
  - **机器相关**：`cs2_video.txt`、`cs2_machine_convars.vcfg`，默认不选，换机恢复可能不兼容。
  - **系统默认**：`trustedlaunch.cfg`、`gamemode_*`、`boot.vcfg` 等，永远不恢复。
  - **缓存副本**：`.bak`、云同步缓存等，永远不恢复。
- 一键备份为独立 zip，复制到新电脑后仍可恢复。
- 恢复前自动生成 `pre-restore` 安全备份，可回滚。
- 每个文件都有 SHA-256 校验；恢复时校验失败会跳过。
- 恢复时严格按 Steam 账号 ID 匹配，不会把配置写进另一个账号。
- 只监听 `127.0.0.1`，带 CSRF 校验和 Host 校验，不对外网开放。

## 使用方式

### 直接运行 exe

双击 `CS2CfgBackup.exe`，浏览器会自动打开 `http://127.0.0.1:5000/`。关闭控制台窗口即可停止程序。

### 从源码运行

```bat
cd /d D:\Software\CS2CfgBackup
python -m pip install -r requirements.txt
python app.py
```

也可以双击 `启动.bat`。

### 备份

1. 打开“配置备份”页。
2. 程序默认选中“推荐备份”的文件。
3. 需要时按平台或类型筛选，手动勾选 / 取消。
4. 点“立即备份”。
5. 在“备份历史”里可以看到 zip，支持下载、恢复、删除。

默认备份目录是程序旁边的 `backups` 文件夹，可在“设置”里修改。

### 换电脑恢复

1. 在新电脑上登录同一个 Steam 账号，并至少启动一次 CS2，让 `userdata\<账号ID>\730` 生成。
2. 安装并登录 5E / 完美平台（如果原备份包含这些平台的配置）。
3. 把备份 zip 复制到新电脑，打开本程序。
4. 进入“备份历史”，点对应备份的“恢复”。
5. 选择：
   - **仅恢复推荐配置**：只写 cfg、键位、平台配置，不碰分辨率和硬件设置。
   - **包含机器相关配置**：同时恢复 `cs2_video.txt` / `cs2_machine_convars.vcfg`，换机后可能需要重新调整。
6. 恢复完成后启动 CS2 检查。

> 建议恢复前关闭 CS2、5E 和完美平台，避免游戏退出时把配置又覆盖回去。

## 备份 zip 结构

```text
CS2CfgBackup_20261129_153000.zip
├─ manifest.json     # 文件清单、来源、平台、SHA-256、恢复路径
├─ README.txt        # 给用户看的恢复说明
└─ files/
   ├─ 0001_autoexec.cfg
   ├─ 0002_cs2_user_keys_0_slot0.vcfg
   └─ ...
```

`manifest.json` 里记录了每个文件的原始来源、平台、Steam 账号 ID、相对路径、大小、修改时间和校验值。恢复时不会直接使用备份里的绝对路径，而是根据当前电脑检测到的目录重新拼出目标路径，并做路径越界检查。

## 安全设计

- 只允许监听回环地址，Host 必须是 `127.0.0.1` / `localhost` / `::1`。
- 所有写操作接口校验 CSRF token。
- 恢复时拒绝 `..`、绝对路径、盘符和非法归档路径。
- 不跟随 junction / symlink 扫描。
- 写入使用临时文件 + `os.replace` 原子替换。
- 系统默认 / 缓存文件永远不恢复。
- Steam 账号不匹配时跳过并报错，不会静默写入第一个账号。
- 恢复前先把将被覆盖的当前文件打包为 `pre-restore` 备份；如果安全备份失败，恢复会停止。

## 设置项

在右上角“设置”里可以手动指定：

- Steam 根目录
- CS2 cfg 目录
- 5E 平台 cfg 目录
- 完美平台 cfg 目录（一般留空）
- 备份保存目录

留空时自动检测。保存后会立即重新扫描。

## 开发与测试

```bat
python -m unittest discover -s tests -v
```

当前测试覆盖：

- 配置读写
- Steam / CS2 / 5E / 完美平台扫描和分类
- 默认选中范围
- 备份 manifest、SHA-256 校验
- 仅推荐配置 / 包含机器配置两种恢复方式
- 换电脑恢复
- Steam 账号不匹配保护
- 路径穿越拒绝
- Flask Host / CSRF 防护

### 构建 exe

```bat
build_exe.bat
```

脚本会安装 / 更新 PyInstaller，把 `templates` 和 `static` 打包进单文件 exe，并把结果复制到项目根目录。

## 目录结构

```text
CS2CfgBackup/
├─ app.py                 # Flask 本地服务
├─ cfgbackup/
│  ├─ config.py           # 配置、路径
│  ├─ discovery.py        # 扫描与分类
│  └─ backup.py           # 备份、校验、恢复
├─ templates/index.html
├─ static/
│  ├─ app.js
│  ├─ style.css
│  └─ favicon.svg
├─ tests/test_cfgbackup.py
├─ tools/make_icon.py
├─ app.ico
├─ requirements.txt
├─ 启动.bat
└─ build_exe.bat
```

## 常见问题

**为什么备份里没有 `cs2_video.txt`？**

它在“机器相关”分类里，默认不选。需要的话手动勾选后再备份；恢复时也要选择“包含机器相关配置”。

**为什么恢复时提示找不到 Steam 账号？**

备份里记录了原电脑的 Steam 账号 ID。新电脑需要先登录同一个账号并启动一次 CS2，生成 `userdata\<账号ID>\730` 后再恢复。程序不会把配置写到其他账号。

**5E / 完美平台的配置恢复后不生效？**

先确认对应平台已安装并登录。5E 的独立配置在 `%APPDATA%\5E对战平台\cfg`；完美平台配置通常在 CS2 游戏 cfg 里。部分平台会在启动游戏时重新生成配置，建议恢复后先不要启动平台，或恢复后立即检查平台设置。

**会修改官方地图或其他游戏文件吗？**

不会。程序只扫描和写入 cfg 类文件，不处理地图、VPK、游戏程序或 Steam 安装文件。

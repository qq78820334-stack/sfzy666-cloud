# sfzy666-cloud

GitHub Actions 定时抓取 SFZY666 频道每日公开节点信息，并把便携状态写入 `cloud/state.json`。

- 状态地址：`https://raw.githubusercontent.com/qq78820334-stack/sfzy666-cloud/main/cloud/state.json`
- 工作流：`.github/workflows/sfzy-cloud.yml`
- 抓取脚本：`cloud_fetch.py`

状态中仅包含作者在视频/简介中公开的口播口令和 Google Drive 链接；不保存本机路径、账号令牌或订阅凭据。

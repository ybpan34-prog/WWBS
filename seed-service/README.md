# WWBS 在线种子库

公开接口：`https://wwbs-seed-library-gaby.netlify.app/.netlify/functions/seeds`

软件上传当前生成的战斗轴种子及选填的公开作者名称。服务校验 WWBS4 至 WWBS8 格式、名称长度、校验码、角色顺序、驻场时间与模块参数后保存，种子为公开共享内容。WWBS8 支持声骸按次数施放。旧格式继续沿用各自的模块索引与参数。

## 接口

- `POST`，JSON `{"seed":"【名字】WWBS4.…","author":"署名"}`：上传或返回相同名称、相同轴的已有条目。兼容旧的`【名字】4.…`，两种前缀保持相同种子身份。作者最多 24 字，可省略；重复上传会保留原条目的署名和时间。
- `GET ?name=关键词`：名称包含检索，按上传时间从新到旧显示最多50项，未填名称时浏览最新上传。检索先按时间排序再截取50项；兼容已有记录，无需重新上传。单次扫描上限5000条索引，超出或结果多于50条时返回`truncated`。
- `GET ?id=条目编号`：下载完整种子。
- `GET ?health=1`：健康检查。支持公开署名的部署返回 `authorNames: true`。

种子对象与检索索引使用Netlify Blobs持久保存。索引按记录独立创建，避免共享索引的并发覆盖；可在上传失败后重试补齐索引。函数提供请求大小和访问频率限制。

## 维护

在本目录执行 `npm ci` 和 `npm test`。部署使用Netlify CLI，项目ID：`bebb5607-61ee-447d-91f1-ce71258b9b4e`。

预览：`npx netlify deploy --site bebb5607-61ee-447d-91f1-ce71258b9b4e --build`。

发布：`npx netlify deploy --site bebb5607-61ee-447d-91f1-ce71258b9b4e --build --prod`。

`.netlify`目录和部署授权不提交到源码。生产使用固定存储名，不在预览部署中写入测试数据；单元检查使用内存存储。


## 安装包下载

旧的 `/.netlify/functions/update-download` 入口已在本版本停用。安装包由 [GitHub Releases](https://github.com/ybpan34-prog/WWBS/releases) 提供。

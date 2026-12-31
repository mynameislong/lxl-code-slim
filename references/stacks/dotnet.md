# .NET 技术栈减法参考

## 1. 唯一静态检查命令（零额外安装）
优先使用项目自带编译器与分析器，不依赖第三方插件。`dotnet build` 会写入 `bin/`、`obj/` 并执行 MSBuild 目标，**仅限可信本地仓库使用**；`diff` / `module` 模式优先只构建受影响的 `.csproj`：
```powershell
dotnet build "<受影响.csproj 或 .sln>" --no-restore --disable-build-servers -nr:false
```
若因首次还原失败且环境允许联网，**先征得用户确认**再执行 `dotnet build`；离线或受限环境下直接跳过并标注 `未验证（未还原）`。

重点提取的死代码与冗余警告：
- `CS0162`（不可达代码）、`CS0219`（已赋值未使用的变量）、`CS8019`（无用 `using`）
- `IDE0005`（未使用指令）、`IDE0051`（未使用的私有成员）、`IDE0052`（只写未读的私有成员）
- `IDE0059`（无用赋值）、`IDE0060`（未使用参数）、`CA1812`（未实例化的内部类）

## 2. 局部验证命令（只跑受影响范围）
```powershell
dotnet build <受影响.csproj>
dotnet test <受影响测试.csproj> --no-build
```
（若测试项目未随上游一起构建，去掉 `--no-build`。）

## 3. 高频误报白名单（严禁直接标删除）
以下场景常被编译器或肉眼误判为“未引用”，默认标 `保留/待人工核实`：
1. **DI 自动扫描注册**：通过 Scrutor / Autofac / 反射批量扫描注册的服务实现类（常触发 `CA1812`）。
2. **Web 与框架入口**：ASP.NET Core Controller、Action、Filter、Middleware、Minimal API 端点、`Program.cs` 扩展方法。
3. **消息与后台任务**：MediatR / MassTransit 的 `IRequestHandler`、`INotificationHandler`、`BackgroundService`、`IHostedService`。
4. **EF Core 与数据映射**：实体类属性、导航属性、`IEntityTypeConfiguration<T>`、Migrations 目录下的迁移文件。
5. **序列化与配置绑定**：`System.Text.Json` / `Newtonsoft.Json` / `IOptions<T>` 绑定的 DTO `public` 属性及 `set`/`init` 访问器。
6. **测试隔离边界**：为隔离外部 IO（数据库、HTTP、文件系统、时钟）而保留的单实现接口。

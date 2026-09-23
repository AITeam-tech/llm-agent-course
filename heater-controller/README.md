# 三档加热控制板：电路分析与参考固件

这里交付照片级电路分析、完整参考控制逻辑以及可在电脑上自动测试的 C11 控制核心。**它不是该板的可烧录固件**：主控型号、芯片引脚、烧录接口、NTC 参数和功率控制方式尚未确认。

- [电路分析、控制规格与实板验证](docs/电路与控制设计.md)
- [控制接口](src/controller.h)
- [控制实现](src/controller.c)
- [合成输入测试](tests/test_controller.c)

## 运行

依赖 C11 编译器和 Make，无第三方库。macOS 可安装 Xcode Command Line Tools；Linux 可安装 GCC 或 Clang 及 Make。

```sh
cd /Users/tianliu/project/liu-job/llm-agent-course/heater-controller
make test
```

测试不访问 USB、不驱动真实电路。测试中的电池阈值、超温阈值及运行时限均为合成配置，不代表这块板的合格参数。项目无必需的环境变量或 `.env`。

## 移植入口

硬件层每 10 ms 读取输入、调用 `controller_step()` 并应用输出。首次上电先强制关闭加热；尚未验证硬件时配置 `hardware_verified=false`，核心会锁定加热。`heat_enable` 只表示允许加热，不能直接假设为某个 MOS 管的高电平或某个 PWM 占空比。

需完成 ADC/NTC 换算、电池估算、充电状态解码、限功率驱动、故障检测、看门狗和 GPIO 安全初始化后，才可以讨论实板烧录。完整接口契约见设计文档。

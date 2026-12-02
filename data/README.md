# 知识库资料

保存可导入的内置嵌入式语料。导入后生成的向量和父块索引由 Milvus 和 SQLite 管理。下方列出全部主题目录及其原文。

## 子目录

| 路径 | 用途 |
| --- | --- |
| [`embedded_kb/`](embedded_kb) | 共 24 篇可导入的 Markdown 原文。 |

## 语料目录与原文

下面的目录只存放可入库原文。批量导入和评测会遍历 `embedded_kb/`，目录说明集中在此页。

| 主题目录 | 原文 | 内容 |
| --- | --- | --- |
| [`01_mcu/`](embedded_kb/01_mcu) · 微控制器 | [`00_MCU全景_概念架构与家族.md`](embedded_kb/01_mcu/00_MCU%E5%85%A8%E6%99%AF_%E6%A6%82%E5%BF%B5%E6%9E%B6%E6%9E%84%E4%B8%8E%E5%AE%B6%E6%97%8F.md) | 综述 MCU 组成、架构类型、外设和主要家族 |
| [`01_mcu/`](embedded_kb/01_mcu) · 微控制器 | [`01_STM32深度_家族时钟与外设.md`](embedded_kb/01_mcu/01_STM32%E6%B7%B1%E5%BA%A6_%E5%AE%B6%E6%97%8F%E6%97%B6%E9%92%9F%E4%B8%8E%E5%A4%96%E8%AE%BE.md) | 介绍 STM32 家族、时钟树、常见外设与开发方式 |
| [`01_mcu/`](embedded_kb/01_mcu) · 微控制器 | [`02_ESP32深度_无线SoC与ESP-IDF.md`](embedded_kb/01_mcu/02_ESP32%E6%B7%B1%E5%BA%A6_%E6%97%A0%E7%BA%BFSoC%E4%B8%8EESP-IDF.md) | 介绍 ESP32 SoC、无线能力、外设和 ESP-IDF |
| [`01_mcu/`](embedded_kb/01_mcu) · 微控制器 | [`03_入门级MCU_8051AVR与PIC.md`](embedded_kb/01_mcu/03_%E5%85%A5%E9%97%A8%E7%BA%A7MCU_8051AVR%E4%B8%8EPIC.md) | 对比 8051、AVR 和 PIC 的架构与适用场景 |
| [`01_mcu/`](embedded_kb/01_mcu) · 微控制器 | [`04_国际大厂与国产替代_全球MCU版图.md`](embedded_kb/01_mcu/04_%E5%9B%BD%E9%99%85%E5%A4%A7%E5%8E%82%E4%B8%8E%E5%9B%BD%E4%BA%A7%E6%9B%BF%E4%BB%A3_%E5%85%A8%E7%90%83MCU%E7%89%88%E5%9B%BE.md) | 梳理国际与国内 MCU 厂商、产品线和替代路线 |
| [`01_mcu/`](embedded_kb/01_mcu) · 微控制器 | [`05_RISC-V_MCU新架构落地.md`](embedded_kb/01_mcu/05_RISC-V_MCU%E6%96%B0%E6%9E%B6%E6%9E%84%E8%90%BD%E5%9C%B0.md) | 介绍 RISC-V 指令集、MCU 生态及移植考虑 |
| [`01_mcu/`](embedded_kb/01_mcu) · 微控制器 | [`06_MCU选型_决策流程与成本核算.md`](embedded_kb/01_mcu/06_MCU%E9%80%89%E5%9E%8B_%E5%86%B3%E7%AD%96%E6%B5%81%E7%A8%8B%E4%B8%8E%E6%88%90%E6%9C%AC%E6%A0%B8%E7%AE%97.md) | 按资源、接口、生态与成本进行器件选型 |
| [`02_rtos/`](embedded_kb/02_rtos) · 实时操作系统 | [`RTOS全景_概念家族与内核机制.md`](embedded_kb/02_rtos/RTOS%E5%85%A8%E6%99%AF_%E6%A6%82%E5%BF%B5%E5%AE%B6%E6%97%8F%E4%B8%8E%E5%86%85%E6%A0%B8%E6%9C%BA%E5%88%B6.md) | 解释任务调度、同步、内核机制和常见 RTOS 家族 |
| [`03_motor_control/`](embedded_kb/03_motor_control) · 电机与驱动 | [`电机控制全景_类型驱动与算法.md`](embedded_kb/03_motor_control/%E7%94%B5%E6%9C%BA%E6%8E%A7%E5%88%B6%E5%85%A8%E6%99%AF_%E7%B1%BB%E5%9E%8B%E9%A9%B1%E5%8A%A8%E4%B8%8E%E7%AE%97%E6%B3%95.md) | 介绍电机类型、驱动、位置检测与控制算法 |
| [`04_wireless/`](embedded_kb/04_wireless) · 无线通信 | [`无线通信全景_协议射频与选型.md`](embedded_kb/04_wireless/%E6%97%A0%E7%BA%BF%E9%80%9A%E4%BF%A1%E5%85%A8%E6%99%AF_%E5%8D%8F%E8%AE%AE%E5%B0%84%E9%A2%91%E4%B8%8E%E9%80%89%E5%9E%8B.md) | 梳理无线协议、射频基础和场景选型 |
| [`05_comm_protocols/`](embedded_kb/05_comm_protocols) · 通信总线 | [`通信协议全景_总线电气与帧机制.md`](embedded_kb/05_comm_protocols/%E9%80%9A%E4%BF%A1%E5%8D%8F%E8%AE%AE%E5%85%A8%E6%99%AF_%E6%80%BB%E7%BA%BF%E7%94%B5%E6%B0%94%E4%B8%8E%E5%B8%A7%E6%9C%BA%E5%88%B6.md) | 梳理 UART、SPI、I²C、CAN 等接口的电气与帧机制 |
| [`06_sensors/`](embedded_kb/06_sensors) · 传感器与信号调理 | [`传感器与信号调理_常见类型与工程实践.md`](embedded_kb/06_sensors/%E4%BC%A0%E6%84%9F%E5%99%A8%E4%B8%8E%E4%BF%A1%E5%8F%B7%E8%B0%83%E7%90%86_%E5%B8%B8%E8%A7%81%E7%B1%BB%E5%9E%8B%E4%B8%8E%E5%B7%A5%E7%A8%8B%E5%AE%9E%E8%B7%B5.md) | 讲解传感器选型、信号调理和采集工程实践 |
| [`07_iot/`](embedded_kb/07_iot) · 物联网通信 | [`IoT通信全景_协议选型与MQTT机制.md`](embedded_kb/07_iot/IoT%E9%80%9A%E4%BF%A1%E5%85%A8%E6%99%AF_%E5%8D%8F%E8%AE%AE%E9%80%89%E5%9E%8B%E4%B8%8EMQTT%E6%9C%BA%E5%88%B6.md) | 比较物联网通信协议并解释 MQTT 的工作方式 |
| [`08_embedded_linux/`](embedded_kb/08_embedded_linux) · 嵌入式 Linux | [`Linux系统全景_内核驱动与构建.md`](embedded_kb/08_embedded_linux/Linux%E7%B3%BB%E7%BB%9F%E5%85%A8%E6%99%AF_%E5%86%85%E6%A0%B8%E9%A9%B1%E5%8A%A8%E4%B8%8E%E6%9E%84%E5%BB%BA.md) | 介绍 Linux 启动、内核、设备驱动与系统构建 |
| [`09_hardware/`](embedded_kb/09_hardware) · 硬件设计 | [`硬件设计全景_模拟电源与完整性.md`](embedded_kb/09_hardware/%E7%A1%AC%E4%BB%B6%E8%AE%BE%E8%AE%A1%E5%85%A8%E6%99%AF_%E6%A8%A1%E6%8B%9F%E7%94%B5%E6%BA%90%E4%B8%8E%E5%AE%8C%E6%95%B4%E6%80%A7.md) | 覆盖模拟电路、电源以及信号与电源完整性 |
| [`10_toolchain/`](embedded_kb/10_toolchain) · 编译与构建工具链 | [`工具链全景_编译链接与构建系统.md`](embedded_kb/10_toolchain/%E5%B7%A5%E5%85%B7%E9%93%BE%E5%85%A8%E6%99%AF_%E7%BC%96%E8%AF%91%E9%93%BE%E6%8E%A5%E4%B8%8E%E6%9E%84%E5%BB%BA%E7%B3%BB%E7%BB%9F.md) | 解释编译、链接、程序布局与构建系统 |
| [`11_qt_hmi/`](embedded_kb/11_qt_hmi) · 图形界面与 Qt | [`GUI与Qt全景_框架事件与渲染.md`](embedded_kb/11_qt_hmi/GUI%E4%B8%8EQt%E5%85%A8%E6%99%AF_%E6%A1%86%E6%9E%B6%E4%BA%8B%E4%BB%B6%E4%B8%8E%E6%B8%B2%E6%9F%93.md) | 梳理嵌入式 GUI、Qt 事件与界面渲染 |
| [`12_embedded_cpp/`](embedded_kb/12_embedded_cpp) · 嵌入式 C++ | [`嵌入式C++全景_语言特性与工程实践.md`](embedded_kb/12_embedded_cpp/%E5%B5%8C%E5%85%A5%E5%BC%8FC%2B%2B%E5%85%A8%E6%99%AF_%E8%AF%AD%E8%A8%80%E7%89%B9%E6%80%A7%E4%B8%8E%E5%B7%A5%E7%A8%8B%E5%AE%9E%E8%B7%B5.md) | 说明 C++ 语言特性、运行成本与嵌入式实践 |
| [`13_debug_testing/`](embedded_kb/13_debug_testing) · 调试与测试 | [`调试与测试全景_观测定位与验证.md`](embedded_kb/13_debug_testing/%E8%B0%83%E8%AF%95%E4%B8%8E%E6%B5%8B%E8%AF%95%E5%85%A8%E6%99%AF_%E8%A7%82%E6%B5%8B%E5%AE%9A%E4%BD%8D%E4%B8%8E%E9%AA%8C%E8%AF%81.md) | 介绍故障观测、定位工具、验证与故障注入 |
| [`14_embedded_security/`](embedded_kb/14_embedded_security) · 嵌入式安全 | [`嵌入式安全全景_威胁模型与防护体系.md`](embedded_kb/14_embedded_security/%E5%B5%8C%E5%85%A5%E5%BC%8F%E5%AE%89%E5%85%A8%E5%85%A8%E6%99%AF_%E5%A8%81%E8%83%81%E6%A8%A1%E5%9E%8B%E4%B8%8E%E9%98%B2%E6%8A%A4%E4%BD%93%E7%B3%BB.md) | 综述嵌入式威胁模型、安全启动及系统防护 |
| [`15_edge_ai/`](embedded_kb/15_edge_ai) · 边缘 AI | [`边缘AI全景_模型部署与推理优化.md`](embedded_kb/15_edge_ai/%E8%BE%B9%E7%BC%98AI%E5%85%A8%E6%99%AF_%E6%A8%A1%E5%9E%8B%E9%83%A8%E7%BD%B2%E4%B8%8E%E6%8E%A8%E7%90%86%E4%BC%98%E5%8C%96.md) | 梳理端侧模型部署、量化和推理性能优化 |
| [`16_automotive/`](embedded_kb/16_automotive) · 汽车电子 | [`汽车电子全景_总线诊断与功能安全.md`](embedded_kb/16_automotive/%E6%B1%BD%E8%BD%A6%E7%94%B5%E5%AD%90%E5%85%A8%E6%99%AF_%E6%80%BB%E7%BA%BF%E8%AF%8A%E6%96%AD%E4%B8%8E%E5%8A%9F%E8%83%BD%E5%AE%89%E5%85%A8.md) | 介绍车载网络、诊断协议和功能安全 |
| [`17_low_power/`](embedded_kb/17_low_power) · 低功耗设计 | [`低功耗全景_功耗构成与电源管理.md`](embedded_kb/17_low_power/%E4%BD%8E%E5%8A%9F%E8%80%97%E5%85%A8%E6%99%AF_%E5%8A%9F%E8%80%97%E6%9E%84%E6%88%90%E4%B8%8E%E7%94%B5%E6%BA%90%E7%AE%A1%E7%90%86.md) | 解释功耗来源、低功耗状态与实测优化 |
| [`18_bootloader_ota/`](embedded_kb/18_bootloader_ota) · 引导与升级 | [`Bootloader与OTA全景_启动分区与可靠升级.md`](embedded_kb/18_bootloader_ota/Bootloader%E4%B8%8EOTA%E5%85%A8%E6%99%AF_%E5%90%AF%E5%8A%A8%E5%88%86%E5%8C%BA%E4%B8%8E%E5%8F%AF%E9%9D%A0%E5%8D%87%E7%BA%A7.md) | 介绍启动链、镜像分区、更新验证和升级回滚 |

## 数据位置

| 路径 | 内容 |
| --- | --- |
| `knowledge.db` | 初始索引使用的 SQLite 数据库，保存父块、文档元数据和入库任务 |
| `index_versions/` | 版本化索引的 SQLite、构建清单和中间缓存 |
| `active_index.json` | 已激活的 SQLite、Milvus 集合及模型绑定 |
| `upload_staging/` | 等待索引 worker 读取的上传文件 |
| `multimodal_cache/` | 视觉模型处理过的 PDF 页面缓存 |

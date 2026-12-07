# 双 EEPROM 共总线地址冲突

以 Microchip 24C02C 数据手册的引脚定义和 7 位地址规则建立两份原理图。两者均含 7 个器件、28 个引脚、4 个网络。唯一的网表差异是 U2 的 A0（1 脚）从 VCC 接到 GND。U1、U2 的 5、6 脚仍共用 `SDA` 和 `SCL`。

| 版本 | U1 | U2 | AssertBoard 结果 |
|---|---|---|---|
| 对照 | `0x50` | `0x51` | `I2C-ADDR` 通过 |
| 冲突 | `0x50` | `0x50` | `I2C-ADDR` 违反，定位 `U1.5` 和 `U2.5`，附 SDA/SCL 网络与地址 |

两份 `.eprj3` 均由客户端实际导出原理图网表。用标准注入命令修改对照网表的同一引脚后，引擎读取的投影与原理图冲突版的现场导出一致。测试还覆盖两个独立总线使用同一地址，以及地址配置脚悬空的情况。[现场读回和判定](native-export-check.json) · [自动注入报告](report.md) · [冲突版导出网表投影](conflict-export.net) · [对照与冲突工程](../../cases/i2c-address-shared/)

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard run cases/i2c-address-shared
python -m assertboard inject cases/i2c-address-shared
# 需要本机嘉立创 EDA 的现场复核
python -m assertboard runtime cases/i2c-address-shared --project cases/i2c-address-shared/control-project --out tmp/i2c-control.json
python -m assertboard runtime cases/i2c-address-shared --project cases/i2c-address-shared/conflict-project --out tmp/i2c-conflict.json
```

地址计算适用于断言明确声明的 7 位目标与直连电平地址脚。未明确接到两种参考电平之一的地址脚返回需人工确认。两版工程面向原理图和寻址验证，使用依据数据手册绘制的符号，保留了原理图检查中对电源标记和标签支线的警告。[数据手册](https://ww1.microchip.com/downloads/en/DeviceDoc/21202h.pdf) · [对照设计](control-design.json) · [冲突设计](conflict-design.json)

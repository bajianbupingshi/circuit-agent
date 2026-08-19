"""M-E2 连接器适配层：EDA/PLM/ERP 连接器接口 + 模拟数据源（POC）。

生产环境需对接真实 EDA 数据库 / PLM / ERP（NDA 环境才有接口文档），
此处只实现协议层：统一 Connector 协议（pull() 返回类型化记录）+
内置模拟记录 + 与 MetadataService 产物链的桥接。

桥接边（可证伪）：
- schematic --validated_by--> task（task.user_request 含 cell 名，与 scenario 匹配同口径）
- bom --derived_from--> schematic（BOM.design = schematic 记录 id）
- bom --requires--> erp_part（BOM item 料号 = ERP 记录料号）
"""
from __future__ import annotations

import logging

log = logging.getLogger("app.connectors")


class EDAConnector:
    """模拟 EDA 数据库：原理图设计对象（cell 名与场景库对齐）。"""

    name = "eda"
    records = [
        {"id": "schematic:ldo", "type": "schematic", "cell": "LDO", "pdk": "SKY130",
         "top_port": "OUT", "netlist_ref": "ldo/ldo.spice"},
        {"id": "schematic:rc_lp", "type": "schematic", "cell": "RC 低通滤波器", "pdk": "-",
         "top_port": "OUT", "netlist_ref": "rc_lp/rc_lp.cir"},
        {"id": "schematic:ota5", "type": "schematic", "cell": "五管 OTA", "pdk": "SKY130",
         "top_port": "OUT", "netlist_ref": "ota5/ota5.spice"},
        {"id": "schematic:bandgap", "type": "schematic", "cell": "带隙基准", "pdk": "-",
         "top_port": "VREF", "netlist_ref": "bandgap/bandgap.cir"},
        {"id": "schematic:schmitt", "type": "schematic", "cell": "施密特触发器", "pdk": "SKY130",
         "top_port": "OUT", "netlist_ref": "schmitt/schmitt.spice"},
    ]

    def pull(self) -> list[dict]:
        return [dict(r) for r in self.records]


class PLMConnector:
    """模拟 PLM：BOM（design 引用 EDA 原理图 id，items 引用 ERP 料号）。"""

    name = "plm"
    records = [
        {"id": "bom:ldo_b1", "type": "bom", "design": "schematic:ldo",
         "items": [{"ref": "M1", "part": "sky130_fd_pr__pfet_01v8", "qty": 1},
                   {"ref": "R1", "part": "R-10k-0402", "qty": 1},
                   {"ref": "C1", "part": "C-100n-0402", "qty": 1}]},
        {"id": "bom:rc_lp_b1", "type": "bom", "design": "schematic:rc_lp",
         "items": [{"ref": "R1", "part": "R-1k-0402", "qty": 1},
                   {"ref": "C1", "part": "C-100n-0402", "qty": 1}]},
        {"id": "bom:ota5_b1", "type": "bom", "design": "schematic:ota5",
         "items": [{"ref": "M1", "part": "sky130_fd_pr__nfet_01v8", "qty": 5}]},
    ]

    def pull(self) -> list[dict]:
        return [dict(r) for r in self.records]


class ERPConnector:
    """模拟 ERP：物料库存与交期。"""

    name = "erp"
    records = [
        {"id": "erp:R-10k-0402", "type": "erp_part", "part": "R-10k-0402",
         "stock": 4200, "lead_time_days": 7},
        {"id": "erp:R-1k-0402", "type": "erp_part", "part": "R-1k-0402",
         "stock": 15000, "lead_time_days": 7},
        {"id": "erp:C-100n-0402", "type": "erp_part", "part": "C-100n-0402",
         "stock": 0, "lead_time_days": 21},
        {"id": "erp:sky130_fd_pr__pfet_01v8", "type": "erp_part",
         "part": "sky130_fd_pr__pfet_01v8", "stock": 0, "lead_time_days": 0},
        {"id": "erp:sky130_fd_pr__nfet_01v8", "type": "erp_part",
         "part": "sky130_fd_pr__nfet_01v8", "stock": 0, "lead_time_days": 0},
    ]

    def pull(self) -> list[dict]:
        return [dict(r) for r in self.records]


class ConnectorService:
    def __init__(self, connectors: list, metadata_service):
        self.connectors = {c.name: c for c in connectors}
        self.metadata = metadata_service
        self._records: dict[str, list[dict]] = {}

    def sync(self) -> dict:
        """拉取全部连接器记录（生产：走各系统 API/DB 链路）。"""
        self._records = {name: c.pull() for name, c in self.connectors.items()}
        log.info("connectors synced: %s", {n: len(r) for n, r in self._records.items()})
        return {name: len(rs) for name, rs in self._records.items()}

    def status(self) -> list[dict]:
        return [{"name": n, "records": len(self._records.get(n, []))}
                for n in sorted(self.connectors)]

    def graph(self) -> dict:
        """外部记录图 + 元数据产物链合并（桥接边按可证伪规则生成）。"""
        nodes: list[dict] = [{"source": n, **r}
                             for n, records in self._records.items() for r in records]
        edges: list[dict] = []
        schematics = {r["id"]: r for r in self._records.get("eda", [])}
        boms = self._records.get("plm", [])
        erp_parts = {r["part"]: r for r in self._records.get("erp", [])}

        for bom in boms:
            if bom["design"] in schematics:
                edges.append({"src": bom["id"], "rel": "derived_from", "dst": bom["design"]})
            for item in bom["items"]:
                part = erp_parts.get(item["part"])
                if part is not None:
                    edges.append({"src": bom["id"], "rel": "requires", "dst": part["id"]})

        meta = self.metadata.graph()
        nodes += meta["nodes"]
        edges += meta["edges"]
        for sc in schematics.values():
            for n in meta["nodes"]:
                if n["type"] == "task" and sc["cell"] in n["user_request"]:
                    edges.append({"src": sc["id"], "rel": "validated_by", "dst": n["id"]})
        return {"nodes": nodes, "edges": edges}

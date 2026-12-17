"""Read-only inventory and operation receipts for the existing VisionLab trial."""

import json
import re
import subprocess
import sys

from visionlab import gce


def inventory(name):
    if not re.fullmatch(r"vl-t4-trial-[0-9]{4}", name):
        raise ValueError("请输入本次 T4 测试名称")
    vm = gce.gcloud("instances", "list", "--filter=name=" + name, read=True, timeout=20)
    disks = gce.gcloud("disks", "list", "--filter=name=" + name, read=True, timeout=20)
    ops = gce.gcloud(
        "operations", "list", "--filter=targetLink:" + name, read=True, timeout=30
    )

    def zone(x):
        return x.get("zone", "").split("/")[-1]

    resources = [
        dict(
            name=name,
            zone=zone(v),
            status=v.get("status"),
            start=v.get("lastStartTimestamp"),
            stop=v.get("lastStopTimestamp"),
            cutoff=v.get("terminationTimestamp"),
            gpu_count=sum(
                g["acceleratorCount"] for g in v.get("guestAccelerators", [])
            ),
        )
        for v in vm
        if v.get("name") == name
    ]
    storage = [
        dict(name=name, zone=zone(d), status=d.get("status"), gb=d.get("sizeGb"))
        for d in disks
        if d.get("name") == name
    ]
    receipts = [
        dict(
            zone=zone(o),
            time=o.get("insertTime"),
            action=o.get("operationType"),
            state=o.get("status"),
            errors=[e.get("code") for e in (o.get("error") or {}).get("errors", [])],
        )
        for o in ops
        if o.get("targetLink", "").endswith("/instances/" + name)
    ]
    return dict(
        project=gce.PROJECT,
        name=name,
        instances=resources,
        disks=storage,
        operations=sorted(receipts, key=lambda x: x["time"] or ""),
        billing="需要另行核对结算报告，资源清单不能证明赠金已抵扣。",
    )


if __name__ == "__main__":
    try:
        result = inventory(sys.argv[1] if len(sys.argv) > 1 else "vl-t4-trial-1217")
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit(
            "云资源状态未知。请检查 gcloud 登录、项目读取权限和网络。未变更任何资源。"
        ) from None
    print(json.dumps(result, ensure_ascii=False, indent=2))

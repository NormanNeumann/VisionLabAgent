#!/bin/bash
# GCE startup probe. Run only with a VM-level stop policy, on synthetic inputs.
set -eu
test "$(uname -s)" = Linux && grep -qx 'Google Compute Engine' /sys/class/dmi/id/product_name || exit 1
exec >/dev/ttyS0 2>&1
if test -e /var/tmp/vl-t4-done; then exit 0; fi
echo VL_TEST_START $(date -u +%FT%TZ)
for i in {1..45}; do
  if nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader; then break; fi
  sleep 3
done
for p in /opt/conda/bin/python /opt/conda/envs/*/bin/python /opt/pytorch/bin/python /opt/venv/bin/python /opt/*/bin/python /usr/local/bin/python3 /usr/bin/python3; do
  if test -x "$p" && "$p" -c 'import torch' >/dev/null 2>&1; then PY="$p"; break; fi
done
if test -z "${PY:-}"; then echo VL_NO_TORCH; exit 1; fi
timeout 120 "$PY" -u - <<'PYEND'
import torch
from torch import nn

assert torch.cuda.is_available() and "T4" in torch.cuda.get_device_name(0)
print("VL_DEVICE", torch.cuda.get_device_name(0), torch.__version__, torch.version.cuda)
torch.manual_seed(42)
x = torch.randn(12, 3, 128, 128, device="cuda")
y = (x[:, 0] + x[:, 1] > 0).long()
net = nn.Sequential(nn.Conv2d(3, 16, 1), nn.ReLU(), nn.Conv2d(16, 2, 1)).cuda()
opt = torch.optim.Adam(net.parameters(), lr=0.03)
for i in range(41):
    loss = nn.functional.cross_entropy(net(x), y)
    if i == 0:
        first = loss.item()
    if i % 10 == 0:
        print("VL_STEP", i, "loss", round(loss.item(), 6))
    opt.zero_grad()
    loss.backward()
    opt.step()
with torch.no_grad():
    v = torch.randn(8, 3, 128, 128, device="cuda")
    acc = (net(v).argmax(1) == (v[:, 0] + v[:, 1] > 0)).float().mean().item()
print("VL_VALID", acc, "peak_mib", round(torch.cuda.max_memory_allocated() / 2**20, 1))
assert loss.item() < first and acc > 0.95
print("VL_GPU_PASS")
PYEND
touch /var/tmp/vl-t4-done
echo VL_TEST_END $(date -u +%FT%TZ)
